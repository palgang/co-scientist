"""One worker execution ("segment") of a hosted run (specs/003 US1, US3; research R2 to R5).

A segment takes the run's lease, restores its workspace from the latest snapshot, screens and
plans the goal on first start, then lets the unchanged supervisor execute the run. While it runs,
a ticker renews the lease, applies steering from the inbox, uploads snapshots, records the run's
spend for the month, and asks the supervisor to pause at the segment's soft deadline, at the team
cap, or when the run is deleted. A segment that paused at its deadline starts the next one.
Completed tasks are never repeated: the supervisor re-queues only tasks that were in flight.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from co_scientist import model_choice, steering
from co_scientist.config import AppConfig, ConfigError
from co_scientist.hosted.launcher import Launcher
from co_scientist.hosted.records import (
    ACTIVE,
    HostedState,
    MonthSpend,
    RunMeta,
    SteeringRequest,
    month_of,
)
from co_scientist.hosted.snapshot import (
    LeaseHeld,
    LeaseKeeper,
    LeaseLost,
    SnapshotWriter,
    download,
)
from co_scientist.hosted.store import PreconditionFailed
from co_scientist.hosted.team import RunNotFound, Team
from co_scientist.memory.sqlite_store import SQLiteMemory
from co_scientist.models.base import utcnow
from co_scientist.models.goal import ResearchGoal, SafetyVerdict
from co_scientist.models.hypothesis import ScientistMark
from co_scientist.models.review import ReviewVerdict
from co_scientist.models.run import Budget, BudgetRaise, Run, RunStatus, StopReason
from co_scientist.models.telemetry import ModelCallRecord
from co_scientist.providers.registry import ProviderRegistry
from co_scientist.supervisor.supervisor import Supervisor

log = logging.getLogger("co_scientist.hosted.worker")

RegistryFactory = Callable[[AppConfig], ProviderRegistry]
# Budget limits must be positive: a run with nothing left gets this, so the supervisor stops at
# once and still writes its meta-review and overview from what exists (FR-014).
NOTHING_LEFT = 1e-9
# Outcomes of a steering request that was claimed but whose result is not (yet) known.
PENDING = "pending"
INTERRUPTED = (
    "outcome unknown: the worker stopped while applying it; check the run before resending"
)


def default_registry(config: AppConfig) -> ProviderRegistry:
    return ProviderRegistry(config.profiles, region_policy=config.region_policy)


@dataclass
class WorkerOptions:
    execution: str = "local"
    tick_s: float = 2.0
    snapshot_every_s: float = 5.0
    cap_check_every_s: float = 30.0
    segment_seconds: int | None = None  # overrides the team setting (tests)
    clock: Callable[[], float] = time.monotonic


@dataclass
class _Segment:
    meta: RunMeta
    memory: SQLiteMemory
    db_path: Path
    writer: SnapshotWriter
    lease: LeaseKeeper
    run_id: str | None = None
    pause_reason: str | None = None
    lost: bool = False
    last_snapshot: float = 0.0
    last_cap_check: float = 0.0
    others_spent: float = 0.0
    steering_errors: list[str] = field(default_factory=list)
    applied: dict[str, str] = field(default_factory=dict)  # request id -> outcome, this segment
    # Serialises lease and snapshot writes. Cancelling the ticker does not stop a call it runs in
    # a thread, so the segment's own release and final upload wait for one still in flight.
    io: threading.Lock = field(default_factory=threading.Lock)


def month_spend_of(memory: SQLiteMemory, month: str) -> MonthSpend:
    """This run's spend in a month, from its own call records (screening and planning too)."""
    spend = MonthSpend(month=month)
    for call in memory.list(ModelCallRecord):
        if month_of(call.created_at) != month:
            continue
        spend.tokens += call.input_tokens + call.output_tokens + call.cache_read_tokens
        if call.estimated_cost_usd is None:
            spend.unpriced_calls += 1
        else:
            spend.cost_usd += call.estimated_cost_usd
    return spend


class Worker:
    def __init__(
        self,
        team: Team,
        config: AppConfig,
        launcher: Launcher,
        workdir: Path,
        registry_factory: RegistryFactory = default_registry,
        options: WorkerOptions | None = None,
    ) -> None:
        self.team = team
        self.config = config
        self.launcher = launcher
        self.workdir = workdir
        self.registry_factory = registry_factory
        self.options = options or WorkerOptions()

    # entry point ---------------------------------------------------------------------
    async def run_segment(self, run_id: str) -> RunMeta:
        try:
            meta = self.team.get_run(run_id)
        except RunNotFound:
            log.warning("run %s does not exist", run_id)
            raise
        if meta.state in (HostedState.REFUSED, HostedState.FAILED, HostedState.DELETED):
            return meta
        lease = LeaseKeeper(self.team.store, run_id, self.options.execution)
        try:
            lease.acquire()
        except LeaseHeld as exc:
            log.info("run %s: %s; exiting", run_id, exc)
            return meta
        db_path = self.workdir / run_id / "workspace.db"
        generation = download(self.team.store, run_id, db_path)
        memory = SQLiteMemory(db_path)
        seg = _Segment(
            meta=meta,
            memory=memory,
            db_path=db_path,
            writer=SnapshotWriter(self.team.store, run_id, generation),
            lease=lease,
            run_id=meta.run_id,
        )
        continue_run = False
        try:
            if meta.state not in ACTIVE:
                # Paused, stopped or completed: only apply steering sent since.
                self._apply_inbox(seg)
                self._save(seg)
                return self.team.get_run(run_id)
            meta = await self._execute(seg)
            continue_run = meta.state == HostedState.BETWEEN_SEGMENTS
            return meta
        except LeaseLost:
            log.warning("run %s: lease lost; this execution stops without writing", run_id)
            return self.team.get_run(run_id)
        except Exception as exc:
            continue_run = self._record_failure(seg, exc)
            raise
        finally:
            with seg.io:
                lease.release()
            memory.close()
            # Only after the lease is released, so the next segment can take it at once.
            if continue_run:
                self._launch_next(run_id)

    def _launch_next(self, run_id: str) -> None:
        """Start the next segment. The worker job has no automatic retries, so a failed segment
        is retried this way too. A launch error is logged, never raised, so it cannot hide the
        segment's own outcome; the run then waits between segments for a resume."""
        try:
            execution = self.launcher.launch(run_id)
        except Exception:
            log.exception("run %s: could not launch the next segment", run_id)
            return
        log.info("run %s: launched %s", run_id, execution)

    # the segment -----------------------------------------------------------------------
    async def _execute(self, seg: _Segment) -> RunMeta:
        settings = self.team.settings()
        seconds = self.options.segment_seconds or settings.segment_seconds
        deadline = self.options.clock() + seconds
        config = self._config_for(seg)
        registry = self.registry_factory(config)
        supervisor = Supervisor(seg.memory, registry, on_event=lambda m: log.info("%s", m))
        try:
            if seg.run_id is None:
                planned = await self._screen_and_plan(seg, supervisor, config)
                if planned is None:
                    return self.team.get_run(seg.meta.id)
            self._apply_inbox(seg)
            self._copy_raises(seg)
            cap_limited = self._apply_cap(seg, settings.monthly_cap_usd)
            seg.meta = self.team.update_run(seg.meta.id, _starting)
            ticker = asyncio.create_task(self._tick(seg, deadline, settings.monthly_cap_usd))
            try:
                run = await supervisor.execute(_planned(seg))
            finally:
                ticker.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await ticker
            if seg.lost:
                raise LeaseLost("lost during the segment")
            self._apply_inbox(seg)
            self._save(seg)
            return self._finish(seg, run, cap_limited)
        finally:
            await registry.aclose()

    def _config_for(self, seg: _Segment) -> AppConfig:
        """The deployment's configuration with this run's own models (specs/009 FR-006, FR-016).

        A planned run keeps the profiles it was planned with, so one redefined since does not
        change its models. Before that, the models recorded on submission are applied. The region
        policy is always the deployment's current one (specs/002 FR-A08).
        """
        if seg.run_id is not None:
            run = seg.memory.find(Run, seg.run_id)
            if run is not None:
                return self.config.model_copy(update={"profiles": run.config.profiles})
        recorded = seg.meta.models
        if recorded is None:
            return self.config
        config = model_choice.with_catalogue(self.config, recorded.chosen.values())
        models: dict[str, str] = {}
        # Only the assignable agents: a record never decides the safety screen's model.
        for agent in model_choice.ASSIGNABLE:
            name = recorded.chosen.get(agent.value) or recorded.defaults.get(agent.value)
            if name is None or name == self.config.model_for(agent):
                continue
            if name not in config.profiles:
                raise ConfigError(
                    f"{agent.value}: the run's model {name!r} is no longer in the deployment's "
                    "configuration"
                )
            models[agent.value] = name
        return model_choice.apply(config, models)

    async def _screen_and_plan(
        self, seg: _Segment, supervisor: Supervisor, config: AppConfig
    ) -> Run | None:
        meta = seg.meta
        goal = ResearchGoal(
            text=meta.goal_text,
            constraints=meta.constraints,
            preferences=meta.preferences,
            seed_hypotheses=meta.seed_hypotheses,
        )
        self.team.update_run(meta.id, lambda m: _status(m, HostedState.RUNNING, "screening goal"))
        goal = await supervisor.screen(goal, config)
        if goal.safety_verdict != SafetyVerdict.ALLOWED:
            self._save(seg)
            self.team.update_run(
                meta.id,
                lambda m: _status(
                    m, HostedState.REFUSED, f"refused by the safety screen: {goal.safety_reason}"
                ),
            )
            return None
        self.team.update_run(meta.id, lambda m: _status(m, HostedState.RUNNING, "planning run"))
        run = await supervisor.plan_run(goal, config, meta.budget)
        seg.run_id = run.id

        def planned(m: RunMeta) -> None:
            m.run_id = run.id

        seg.meta = self.team.update_run(meta.id, planned)
        self._save(seg)
        return run

    def _copy_raises(self, seg: _Segment) -> None:
        """Record in the workspace the cost limit raises made since the last segment (specs/010).
        The limit itself is in the run's budget, which `_apply_cap` applies."""
        for raised in seg.meta.budget_raises:
            if seg.memory.find(BudgetRaise, raised.id) is None:
                seg.memory.put(raised.model_copy())

    def _apply_cap(self, seg: _Segment, cap: float) -> bool:
        """Lower the run's cost limit to what the team has left this month (research R5)."""
        run_id = _planned(seg)
        own_spent = self._write_spend(seg).cost_usd
        team_spent = self.team.month_spend().cost_usd
        seg.others_spent = team_spent - own_spent
        remaining = max(0.0, cap - team_spent)
        run = seg.memory.get(Run, run_id)
        own = seg.meta.budget.max_cost_usd
        limit = run.usage.cost_usd + remaining
        cap_binding = own is None or limit < own
        effective = min(own, limit) if own is not None else limit
        data = seg.meta.budget.model_dump()
        data["max_cost_usd"] = max(effective, NOTHING_LEFT)
        run.config.budget = Budget(**data)
        seg.memory.put(run)
        return cap_binding

    async def _tick(self, seg: _Segment, deadline: float, cap: float) -> None:
        """Run the ticker until cancelled. A lost lease pauses the run and ends the ticker; any
        other error (a transient bucket failure, say) is logged and the step retried next tick,
        so the supervisor never runs on without lease renewal or deadline checks."""
        while True:
            await asyncio.sleep(self.options.tick_s)
            try:
                await self._tick_once(seg, deadline, cap)
            except LeaseLost:
                seg.lost = True
                self._request_pause(seg, "lease")
                return
            except Exception:
                log.exception("run %s: ticker step failed; retrying", seg.meta.id)

    async def _tick_once(self, seg: _Segment, deadline: float, cap: float) -> None:
        # Bucket calls run in a thread so they do not stall the supervisor's model calls. The
        # workspace itself is only touched on this thread: its SQLite connection is not shared.
        await asyncio.to_thread(self._renew, seg)
        self._apply_inbox(seg)
        now = self.options.clock()
        if now >= deadline:
            self._request_pause(seg, "segment")
        if now - seg.last_cap_check >= self.options.cap_check_every_s:
            seg.last_cap_check = now
            own_spent = self._write_spend(seg).cost_usd
            team_spent = (await asyncio.to_thread(self.team.month_spend)).cost_usd
            # The segment's cost limit already covers this run's own spend; pause only
            # when other runs used the team's remainder after the segment started.
            if team_spent >= cap and team_spent - own_spent > seg.others_spent:
                self._request_pause(seg, "cap")
            current = await asyncio.to_thread(self.team.get_run, seg.meta.id)
            if current.state == HostedState.DELETED:
                self._request_pause(seg, "deleted")
        if now - seg.last_snapshot >= self.options.snapshot_every_s:
            await asyncio.to_thread(self._upload, seg)
            self._after_upload(seg)

    def _request_pause(self, seg: _Segment, reason: str) -> None:
        if seg.pause_reason is not None or seg.run_id is None:
            return
        try:
            steering.request_pause(seg.memory, seg.run_id)
            seg.pause_reason = reason
        except steering.SteeringError:
            pass  # not running (yet or any more): nothing to pause

    # steering inbox ----------------------------------------------------------------------
    def _apply_inbox(self, seg: _Segment) -> None:
        if seg.run_id is None:
            return  # applied once the run is planned
        for key, request in self.team.inbox(seg.meta.id):
            record = f"runs/{seg.meta.id}/steering/{request.id}.json"
            # Adding a hypothesis or a review is not idempotent, so a request is applied at most
            # once: it is claimed (its record written as pending) before it is applied, and a
            # retry after a store error finds the claim. A claim left by an earlier segment that
            # stopped before recording the outcome is reported as interrupted, not re-applied;
            # the scientist can send it again.
            existing = self.team.store.get(record)
            outcome = seg.applied.get(request.id)
            if existing is None and outcome is None:
                self._write_outcome(record, request, PENDING)
                outcome = self._apply(seg, request)
                seg.applied[request.id] = outcome
                log.info(
                    "run %s: steering %s by %s: %s",
                    seg.meta.id,
                    request.action,
                    request.actor,
                    outcome,
                )
            if outcome is None and existing is not None:
                stored = SteeringRequest.model_validate_json(existing.data)
                if stored.payload.get("outcome") == PENDING:
                    outcome = INTERRUPTED
            if outcome is not None:
                self._write_outcome(record, request, outcome)
            self.team.store.delete(key)

    def _write_outcome(self, record: str, request: SteeringRequest, outcome: str) -> None:
        self.team.store.put(
            record,
            request.model_copy(update={"payload": {**request.payload, "outcome": outcome}})
            .model_dump_json()
            .encode(),
        )

    def _apply(self, seg: _Segment, request: SteeringRequest) -> str:
        run_id = _planned(seg)
        p = request.payload
        try:
            if request.action == "add_hypothesis":
                h = steering.add_hypothesis(
                    seg.memory,
                    run_id,
                    summary=str(p.get("summary", "")),
                    rationale=str(p.get("rationale", "")),
                    experiment=str(p.get("experiment", "")),
                    title=str(p.get("title", "")),
                )
                return f"added {h.id}"
            if request.action == "add_review":
                review, _ = steering.add_review(
                    seg.memory,
                    str(p["hypothesis_id"]),
                    ReviewVerdict(p.get("verdict", "pass")),
                    critique=str(p.get("critique", "")),
                    scores={str(k): int(v) for k, v in dict(p.get("scores") or {}).items()},
                )
                return f"added {review.id}"
            if request.action == "mark":
                control = steering.mark(
                    seg.memory, str(p["hypothesis_id"]), ScientistMark(p["mark"])
                )
                return control.outcome or "queued for the running supervisor"
            if request.action == "pause":
                steering.request_pause(seg.memory, run_id)
                return "pause requested"
        except (steering.SteeringError, KeyError, ValueError) as exc:
            return f"refused: {exc}"
        return f"refused: unknown action {request.action}"

    # persistence -------------------------------------------------------------------------
    def _write_spend(self, seg: _Segment) -> MonthSpend:
        spend = month_spend_of(seg.memory, month_of(utcnow()))
        self.team.write_spend(seg.meta.id, spend)
        return spend

    def _save(self, seg: _Segment) -> None:
        if seg.lost:
            return
        self._upload(seg)
        self._after_upload(seg)

    def _renew(self, seg: _Segment) -> None:
        with seg.io:
            seg.lease.renew()

    def _upload(self, seg: _Segment) -> None:
        """Upload a snapshot; it reads the database through its own connection."""
        if seg.lost:
            return
        try:
            with seg.io:
                seg.writer.upload(seg.db_path)
        except PreconditionFailed as exc:
            seg.lost = True
            raise LeaseLost("snapshot was written by another worker") from exc
        seg.last_snapshot = self.options.clock()

    def _after_upload(self, seg: _Segment) -> None:
        if seg.lost:
            return
        spend = self._write_spend(seg)
        progress = _progress(seg)

        def update(m: RunMeta) -> None:
            m.spend_usd, m.unpriced_calls, m.tokens = (
                spend.cost_usd,
                spend.unpriced_calls,
                spend.tokens,
            )
            if progress and m.state == HostedState.RUNNING:
                m.status_message = progress

        self.team.update_run(seg.meta.id, update)

    def _finish(self, seg: _Segment, run: Run, cap_limited: bool) -> RunMeta:
        reason = seg.pause_reason

        at_cap = cap_limited and run.stop_reason == StopReason.BUDGET
        note = " (stopped at the team's monthly cap)" if at_cap else ""

        def finish(m: RunMeta) -> None:
            m.consecutive_failures = 0
            if m.state == HostedState.DELETED or reason == "deleted":
                m.state, m.status_message = HostedState.DELETED, "deleted"
            elif run.status == RunStatus.COMPLETED:
                m.state, m.status_message = (
                    HostedState.COMPLETED,
                    (run.status_message or "completed") + note,
                )
            elif run.status == RunStatus.REFUSED:
                m.state, m.status_message = HostedState.REFUSED, run.status_message or "refused"
            elif run.status == RunStatus.PAUSED and reason == "segment":
                m.state, m.status_message = (
                    HostedState.BETWEEN_SEGMENTS,
                    "continuing in a new worker",
                )
            elif run.status == RunStatus.PAUSED and reason == "cap":
                m.state, m.status_message = (
                    HostedState.STOPPED,
                    "stopped: the team's monthly cap is reached",
                )
            elif run.status == RunStatus.PAUSED:
                m.state, m.status_message = HostedState.PAUSED, "paused by its owner"
            else:
                m.state = HostedState.STOPPED
                m.status_message = (run.status_message or run.status.value) + note

        meta = self.team.update_run(seg.meta.id, finish)
        if meta.state == HostedState.DELETED:
            self.team.delete_run_data(meta.id)
        return meta

    def _record_failure(self, seg: _Segment, exc: Exception) -> bool:
        """Count the failure; True when the run should be retried in a new segment."""
        log.exception("run %s: segment failed", seg.meta.id)
        with contextlib.suppress(Exception):
            self._save(seg)
        limit = self.team.settings().max_consecutive_failures

        def failed(m: RunMeta) -> None:
            m.consecutive_failures += 1
            if m.consecutive_failures >= limit:
                m.state = HostedState.FAILED
                m.status_message = (
                    f"failed {m.consecutive_failures} times in a row: {type(exc).__name__}: {exc}"[
                        :500
                    ]
                )
            else:
                m.state = HostedState.BETWEEN_SEGMENTS
                m.status_message = f"retrying after {type(exc).__name__}"

        return self.team.update_run(seg.meta.id, failed).state == HostedState.BETWEEN_SEGMENTS


def _planned(seg: _Segment) -> str:
    if seg.run_id is None:
        raise RuntimeError(f"run {seg.meta.id} has no planned workspace run yet")
    return seg.run_id


def _status(meta: RunMeta, state: HostedState, message: str) -> None:
    meta.state, meta.status_message = state, message


def _starting(meta: RunMeta) -> None:
    meta.state = HostedState.RUNNING
    meta.segments += 1
    meta.status_message = f"running (segment {meta.segments})"


def _progress(seg: _Segment) -> str | None:
    if seg.run_id is None:
        return None
    run = seg.memory.find(Run, seg.run_id)
    if run is None:
        return None
    return f"iteration {run.iteration}, {run.usage.tokens} tokens"
