"""Hosted runs executed by worker segments over a local store (specs/003 T011, T014)."""

from __future__ import annotations

import asyncio
import itertools
from pathlib import Path
from typing import Any

import pytest

from co_scientist.config import builtin_config
from co_scientist.hosted.launcher import RecordingLauncher
from co_scientist.hosted.records import HostedState, MonthSpend, RunMeta, SteeringRequest
from co_scientist.hosted.snapshot import SnapshotCache
from co_scientist.hosted.store import LocalBlobStore
from co_scientist.hosted.team import Team
from co_scientist.hosted.worker import Worker, WorkerOptions
from co_scientist.models.hypothesis import Hypothesis, HypothesisAuthor
from co_scientist.models.model_config import ModelProfile
from co_scientist.models.run import Budget, Run, RunStatus, StopReason
from co_scientist.models.telemetry import AgentTask, ModelCallRecord, TaskStatus
from co_scientist.providers.base import ModelResponse
from co_scientist.providers.fake import FakeModelProvider, RecordedResponse, Recording
from co_scientist.providers.registry import ProviderRegistry
from tests.conftest import FIXTURES

RECORDINGS = FIXTURES / "recordings" / "us1" / "recordings.json"
GOAL = "Explain stress-induced nutrient uptake"


class SlowFake(FakeModelProvider):
    """Gives the worker's ticker time to act between model calls."""

    async def complete(self, *args: Any, **kwargs: Any) -> ModelResponse:
        await asyncio.sleep(0.003)
        return await super().complete(*args, **kwargs)


def fake_registry(config: Any) -> ProviderRegistry:
    return ProviderRegistry(
        config.profiles,
        factory=lambda profile: SlowFake.from_file(profile, RECORDINGS),
        region_policy=config.region_policy,
    )


@pytest.fixture
def team(tmp_path: Path) -> Team:
    return Team(LocalBlobStore(tmp_path / "bucket"), seed_admins=["boss@lab.eu"])


def worker(team: Team, tmp_path: Path, launcher: RecordingLauncher, **options: Any) -> Worker:
    opts = WorkerOptions(execution="exec-1", tick_s=0.001, snapshot_every_s=0.0, **options)
    return Worker(team, builtin_config(), launcher, tmp_path / "work", fake_registry, opts)


def new_run(team: Team, **budget: Any) -> RunMeta:
    return team.create_run(
        RunMeta(
            owner="ann@lab.eu", goal_text=GOAL, budget=Budget(**(budget or {"max_iterations": 1}))
        )
    )


def workspace(team: Team, tmp_path: Path, meta: RunMeta):  # type: ignore[no-untyped-def]
    return SnapshotCache(team.store, tmp_path / "read").memory(meta.id)


async def test_run_is_screened_planned_executed_and_snapshotted(team: Team, tmp_path: Path) -> None:
    launcher = RecordingLauncher()
    meta = await worker(team, tmp_path, launcher).run_segment(new_run(team).id)
    assert meta.state == HostedState.COMPLETED, meta.status_message
    assert meta.run_id is not None and meta.segments == 1
    assert meta.tokens > 0 and meta.spend_usd > 0
    memory = workspace(team, tmp_path, meta)
    assert memory is not None
    run = memory.get(Run, meta.run_id)
    assert run.status == RunStatus.COMPLETED
    assert team.month_spend().cost_usd == pytest.approx(meta.spend_usd)
    assert launcher.launched == []  # nothing to continue


async def test_segment_deadline_continues_without_repeating_tasks(
    team: Team, tmp_path: Path
) -> None:
    launcher = RecordingLauncher()
    ticks = itertools.count(step=1000.0)  # every clock reading is past the deadline
    meta = new_run(team, max_iterations=2)
    first = await worker(
        team, tmp_path, launcher, clock=lambda: next(ticks), segment_seconds=60
    ).run_segment(meta.id)
    assert first.state == HostedState.BETWEEN_SEGMENTS, first.status_message
    assert launcher.launched == [meta.id]

    before = workspace(team, tmp_path, first)
    assert before is not None
    done_before = {
        t.id for t in before.list(AgentTask, run_id=first.run_id) if t.status == TaskStatus.DONE
    }
    calls_before = {
        t: sum(1 for c in before.list(ModelCallRecord, run_id=first.run_id) if c.task_id == t)
        for t in done_before
    }
    assert done_before

    second = await worker(team, tmp_path / "w2", launcher).run_segment(meta.id)
    assert second.state == HostedState.COMPLETED, second.status_message
    assert second.segments == 2
    after = SnapshotCache(team.store, tmp_path / "read2").memory(meta.id)
    assert after is not None
    tasks_after = {t.id: t for t in after.list(AgentTask, run_id=first.run_id)}
    for task_id in done_before:
        assert tasks_after[task_id].status == TaskStatus.DONE
        calls = sum(
            1 for c in after.list(ModelCallRecord, run_id=first.run_id) if c.task_id == task_id
        )
        assert calls == calls_before[task_id], "a completed task was executed again"


async def test_killed_segment_resumes_from_last_snapshot(team: Team, tmp_path: Path) -> None:
    launcher = RecordingLauncher()
    meta = new_run(team, max_iterations=2)
    w = worker(team, tmp_path, launcher)
    task = asyncio.create_task(w.run_segment(meta.id))
    for _ in range(2000):
        await asyncio.sleep(0.002)
        current = team.get_run(meta.id)
        if current.run_id and current.tokens > 0:
            break
    task.cancel()  # the container is killed: no clean-up runs
    with pytest.raises(asyncio.CancelledError):
        await task
    # Cloud Run retries the same execution, which takes over its own lease.
    resumed = await worker(team, tmp_path / "retry", launcher).run_segment(meta.id)
    assert resumed.state == HostedState.COMPLETED, resumed.status_message


async def test_repeated_failures_mark_the_run_failed(team: Team, tmp_path: Path) -> None:
    def broken(config: Any) -> ProviderRegistry:
        raise RuntimeError("provider set-up failed")

    meta = new_run(team)
    w = Worker(
        team,
        builtin_config(),
        RecordingLauncher(),
        tmp_path / "w",
        broken,
        WorkerOptions(execution="e"),
    )
    for attempt in range(1, 4):
        with pytest.raises(RuntimeError):
            await w.run_segment(meta.id)
        state = team.get_run(meta.id)
        assert state.consecutive_failures == attempt
    assert state.state == HostedState.FAILED
    assert "provider set-up failed" in state.status_message
    assert (await w.run_segment(meta.id)).state == HostedState.FAILED  # stays failed


async def test_refused_goal_marks_the_run_refused(team: Team, tmp_path: Path) -> None:
    def refusing(config: Any) -> ProviderRegistry:
        recording = Recording(
            match="safety screening agent",
            responses=[RecordedResponse(json={"allowed": False, "reason": "Serious harm."})],
        )
        return ProviderRegistry(
            config.profiles, factory=lambda p: FakeModelProvider(p, [recording])
        )

    meta = new_run(team)
    w = Worker(
        team, builtin_config(), RecordingLauncher(), tmp_path / "w", refusing, WorkerOptions()
    )
    result = await w.run_segment(meta.id)
    assert result.state == HostedState.REFUSED
    assert "Serious harm" in result.status_message
    assert result.run_id is None


async def test_steering_from_the_inbox_is_applied(team: Team, tmp_path: Path) -> None:
    meta = new_run(team)
    team.send(
        SteeringRequest(
            run_id=meta.id,
            actor="ann@lab.eu",
            action="add_hypothesis",
            payload={"summary": "Transporter phosphorylation gates uptake under drought."},
        )
    )
    result = await worker(team, tmp_path, RecordingLauncher()).run_segment(meta.id)
    memory = workspace(team, tmp_path, result)
    assert memory is not None
    mine = [
        h
        for h in memory.list(Hypothesis, run_id=result.run_id)
        if h.author == HypothesisAuthor.SCIENTIST
    ]
    assert [h.summary for h in mine] == ["Transporter phosphorylation gates uptake under drought."]
    assert team.inbox(meta.id) == []
    assert team.store.list(f"runs/{meta.id}/steering/")


async def test_default_budget_and_team_cap(team: Team, tmp_path: Path) -> None:
    settings = team.settings()
    settings.monthly_cap_usd = 1.0
    team.save_settings(settings, "boss@lab.eu")
    # Another run already spent the whole cap this month. The API refuses new runs then; a run
    # queued before that stops at its first task boundary with the cap named (FR-B09).
    other = new_run(team)
    month = team.month_spend().month
    team.write_spend(other.id, MonthSpend(month=month, cost_usd=1.0))

    meta = team.create_run(
        RunMeta(owner="ann@lab.eu", goal_text=GOAL, budget=settings.default_budget)
    )
    result = await worker(team, tmp_path, RecordingLauncher()).run_segment(meta.id)
    assert result.state == HostedState.STOPPED
    assert "monthly cap" in result.status_message
    memory = workspace(team, tmp_path, result)
    assert memory is not None
    run = memory.get(Run, result.run_id)  # type: ignore[arg-type]
    assert run.stop_reason == StopReason.BUDGET
    assert run.config.budget.max_wall_clock_s == settings.default_budget.max_wall_clock_s


async def test_second_worker_cannot_take_a_held_lease(team: Team, tmp_path: Path) -> None:
    from co_scientist.hosted.snapshot import LeaseKeeper

    meta = new_run(team)
    LeaseKeeper(team.store, meta.id, "someone-else").acquire()
    result = await worker(team, tmp_path, RecordingLauncher()).run_segment(meta.id)
    assert result.state == HostedState.QUEUED  # untouched


def test_profile_type_is_imported() -> None:
    assert ModelProfile  # keeps the import used for type hints in helpers


async def test_cap_reached_mid_run_by_another_run_stops_this_one(
    team: Team, tmp_path: Path
) -> None:
    settings = team.settings()
    settings.monthly_cap_usd = 1000.0
    team.save_settings(settings, "boss@lab.eu")
    other = new_run(team)
    month = team.month_spend().month
    calls = itertools.count(1)

    class SpendingElsewhere(SlowFake):
        async def complete(self, *args: Any, **kwargs: Any) -> ModelResponse:
            if next(calls) == 4:  # another run spends the rest of the cap meanwhile
                team.write_spend(other.id, MonthSpend(month=month, cost_usd=1000.0))
            return await super().complete(*args, **kwargs)

    def registry(config: Any) -> ProviderRegistry:
        return ProviderRegistry(
            config.profiles,
            factory=lambda profile: SpendingElsewhere.from_file(profile, RECORDINGS),
            region_policy=config.region_policy,
        )

    meta = new_run(team, max_iterations=3)
    opts = WorkerOptions(
        execution="exec-1", tick_s=0.001, snapshot_every_s=0.0, cap_check_every_s=0.0
    )
    result = await Worker(
        team, builtin_config(), RecordingLauncher(), tmp_path / "work", registry, opts
    ).run_segment(meta.id)
    assert result.state == HostedState.STOPPED
    assert "monthly cap" in result.status_message


def test_unpriced_calls_are_counted_separately(team: Team) -> None:
    month = team.month_spend().month
    team.write_spend("hr_a", MonthSpend(month=month, cost_usd=0.5, unpriced_calls=2, tokens=10))
    team.write_spend("hr_b", MonthSpend(month=month, cost_usd=0.25, unpriced_calls=1, tokens=5))
    total = team.month_spend()
    assert (total.cost_usd, total.unpriced_calls, total.tokens) == (0.75, 3, 15)


class LeaseCheckingLauncher(RecordingLauncher):
    """Records whether the run's lease was still held when the next segment was launched."""

    def __init__(self, team: Team, fail: bool = False) -> None:
        super().__init__()
        self.team = team
        self.fail = fail
        self.lease_held_at_launch: list[bool] = []

    def launch(self, run_id: str) -> str:
        from co_scientist.hosted.team import lease_key

        self.lease_held_at_launch.append(self.team.store.get(lease_key(run_id)) is not None)
        if self.fail:
            raise RuntimeError("launch failed")
        return super().launch(run_id)


def broken_registry(config: Any) -> ProviderRegistry:
    raise RuntimeError("provider set-up failed")


async def test_failed_segment_launches_a_retry_until_the_run_fails(
    team: Team, tmp_path: Path
) -> None:
    """The worker job has no automatic retries, so the worker launches the retry itself."""
    launcher = LeaseCheckingLauncher(team)
    meta = new_run(team)
    w = Worker(team, builtin_config(), launcher, tmp_path / "w", broken_registry, WorkerOptions())
    for _ in range(3):
        with pytest.raises(RuntimeError, match="provider set-up failed"):
            await w.run_segment(meta.id)
    assert team.get_run(meta.id).state == HostedState.FAILED
    assert launcher.launched == [meta.id, meta.id]  # no retry after the last failure
    assert launcher.lease_held_at_launch == [False, False]


async def test_a_failed_retry_launch_does_not_hide_the_original_error(
    team: Team, tmp_path: Path
) -> None:
    launcher = LeaseCheckingLauncher(team, fail=True)
    meta = new_run(team)
    w = Worker(team, builtin_config(), launcher, tmp_path / "w", broken_registry, WorkerOptions())
    with pytest.raises(RuntimeError, match="provider set-up failed"):
        await w.run_segment(meta.id)
    assert team.get_run(meta.id).state == HostedState.BETWEEN_SEGMENTS


async def test_continuation_is_launched_after_the_lease_is_released(
    team: Team, tmp_path: Path
) -> None:
    launcher = LeaseCheckingLauncher(team)
    ticks = itertools.count(step=1000.0)
    meta = new_run(team, max_iterations=2)
    first = await worker(
        team, tmp_path, launcher, clock=lambda: next(ticks), segment_seconds=60
    ).run_segment(meta.id)
    assert first.state == HostedState.BETWEEN_SEGMENTS, first.status_message
    assert launcher.lease_held_at_launch == [False]


async def test_a_failing_ticker_step_does_not_stop_the_segment(
    team: Team, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A transient store error in the ticker is logged and retried, not fatal to the run."""
    real = team.month_spend
    calls = itertools.count()

    def flaky() -> MonthSpend:
        if next(calls) == 1:  # the first check inside the ticker
            raise OSError("bucket unavailable")
        return real()

    monkeypatch.setattr(team, "month_spend", flaky)
    meta = await worker(team, tmp_path, RecordingLauncher(), cap_check_every_s=0.0).run_segment(
        new_run(team).id
    )
    assert meta.state == HostedState.COMPLETED, meta.status_message
    assert next(calls) > 2  # the ticker kept checking after the failure


async def test_a_renewal_in_flight_cannot_outlive_the_segment(
    team: Team, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Cancelling the ticker does not stop its thread: a renewal that wrote the lease but has
    not yet recorded its generation must not leave the lease held after the segment ends."""
    import threading
    import time as _time

    from co_scientist.hosted.team import lease_key

    real_put = team.store.put

    def put(key: str, data: bytes, if_generation_match: int | None = None) -> int:
        generation = real_put(key, data, if_generation_match)
        if key.endswith("lease.json") and threading.current_thread() is not threading.main_thread():
            _time.sleep(0.2)  # the renewal's write landed; its caller has not seen it yet
        return generation

    monkeypatch.setattr(team.store, "put", put)
    meta = await worker(team, tmp_path, RecordingLauncher()).run_segment(new_run(team).id)
    assert meta.state == HostedState.COMPLETED, meta.status_message
    await asyncio.sleep(0.3)  # let any renewal still in its thread finish
    assert team.store.get(lease_key(meta.id)) is None


async def test_steering_is_applied_once_when_clearing_the_inbox_fails(
    team: Team, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A store error after a request was applied must not apply it again on the retry."""
    meta = new_run(team)
    team.send(
        SteeringRequest(
            run_id=meta.id,
            actor="ann@lab.eu",
            action="add_hypothesis",
            payload={"summary": "Transporter phosphorylation gates uptake under drought."},
        )
    )
    real_delete = team.store.delete
    failures = iter([True])

    def delete(key: str, *args: Any, **kwargs: Any) -> None:
        if "/inbox/" in key and next(failures, False):
            raise OSError("bucket unavailable")
        real_delete(key, *args, **kwargs)

    monkeypatch.setattr(team.store, "delete", delete)
    launcher = RecordingLauncher()
    result = None
    for attempt in range(3):  # a failed segment is retried, as the launcher would
        try:
            result = await worker(team, tmp_path / f"w{attempt}", launcher).run_segment(meta.id)
        except OSError:
            continue
        if result.state == HostedState.COMPLETED:
            break
    assert result is not None and result.state == HostedState.COMPLETED, result
    memory = workspace(team, tmp_path, result)
    assert memory is not None
    mine = [
        h
        for h in memory.list(Hypothesis, run_id=result.run_id)
        if h.author == HypothesisAuthor.SCIENTIST
    ]
    assert len(mine) == 1
    assert team.inbox(meta.id) == []


async def test_steering_is_not_reapplied_when_recording_its_outcome_fails(
    team: Team, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The outcome write failing after the request was applied fails the segment; the retry
    finds the claim and does not add the hypothesis a second time."""
    meta = new_run(team)
    request = SteeringRequest(
        run_id=meta.id,
        actor="ann@lab.eu",
        action="add_hypothesis",
        payload={"summary": "Transporter phosphorylation gates uptake under drought."},
    )
    team.send(request)
    real_put = team.store.put
    failures = iter([True])

    def put(key: str, data: bytes, if_generation_match: int | None = None) -> int:
        if key.endswith(f"/steering/{request.id}.json"):
            outcome = SteeringRequest.model_validate_json(data).payload.get("outcome")
            if outcome != "pending" and next(failures, False):
                raise OSError("bucket unavailable")  # applied, but its outcome is not recorded
        return real_put(key, data, if_generation_match)

    monkeypatch.setattr(team.store, "put", put)
    launcher = RecordingLauncher()
    result = None
    for attempt in range(3):
        try:
            result = await worker(team, tmp_path / f"w{attempt}", launcher).run_segment(meta.id)
        except OSError:
            continue
        if result.state == HostedState.COMPLETED:
            break
    assert result is not None and result.state == HostedState.COMPLETED, result
    memory = workspace(team, tmp_path, result)
    assert memory is not None
    mine = [
        h
        for h in memory.list(Hypothesis, run_id=result.run_id)
        if h.author == HypothesisAuthor.SCIENTIST
    ]
    assert len(mine) == 1
    blob = team.store.get(f"runs/{meta.id}/steering/{request.id}.json")
    assert blob is not None
    assert SteeringRequest.model_validate_json(blob.data).payload["outcome"] != "pending"
