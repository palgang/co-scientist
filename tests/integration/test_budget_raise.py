"""A run stopped on its cost limit continues under a higher one (specs/010 US1)."""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path

import pytest

from co_scientist import steering
from co_scientist.agents.meta_review import FEEDBACK, OVERVIEW
from co_scientist.config import builtin_config
from co_scientist.hosted.launcher import RecordingLauncher
from co_scientist.hosted.records import HostedState
from co_scientist.hosted.store import LocalBlobStore
from co_scientist.hosted.team import Team
from co_scientist.memory.sqlite_store import SQLiteMemory
from co_scientist.models.base import AgentName
from co_scientist.models.goal import ResearchGoal
from co_scientist.models.hypothesis import Hypothesis, HypothesisStatus
from co_scientist.models.review import Review, Reviewer, ReviewKind, ReviewVerdict
from co_scientist.models.run import Budget, BudgetRaise, Run, RunStatus, StopReason
from co_scientist.models.telemetry import AgentTask, ModelCallRecord, TaskStatus
from co_scientist.models.tournament import MetaReview
from co_scientist.providers.fake import FakeModelProvider
from co_scientist.providers.registry import ProviderRegistry, check_capabilities
from co_scientist.supervisor.budget import OVERRUN_TOLERANCE, BudgetTracker
from co_scientist.supervisor.supervisor import Supervisor, _RunState
from co_scientist.supervisor.task_queue import TaskQueue
from tests.integration.test_hosted_runs import RECORDINGS, new_run, worker, workspace

FIRST, RAISED = 0.7, 1.1


def new_supervisor(memory: SQLiteMemory) -> Supervisor:
    registry = ProviderRegistry(
        builtin_config().profiles,
        factory=lambda profile: FakeModelProvider.from_file(profile, RECORDINGS),
    )
    return Supervisor(memory, registry, seed=3)


async def stopped_run(memory: SQLiteMemory) -> Run:
    supervisor = new_supervisor(memory)
    app = builtin_config()
    goal = await supervisor.screen(ResearchGoal(text="Explain stress-induced uptake"), app)
    budget = Budget(max_cost_usd=FIRST, max_iterations=50)
    run = await supervisor.plan_run(goal, app, budget, concurrency=3, hypotheses_per_iteration=4)
    run = await supervisor.execute(run.id)
    assert (run.status, run.stop_reason) == (RunStatus.STOPPED, StopReason.BUDGET)
    return run


def raise_limit(memory: SQLiteMemory, run: Run, new: float = RAISED) -> BudgetRaise:
    raised = BudgetRaise(run_id=run.id, previous_usd=FIRST, new_usd=new, by="scientist")
    run.config.budget = run.config.budget.model_copy(update={"max_cost_usd": new})
    memory.put(raised)
    memory.put(run)
    return raised


def calls_per_task(memory: SQLiteMemory, run: Run) -> dict[str, int]:
    done = [t for t in memory.list(AgentTask, run_id=run.id) if t.status == TaskStatus.DONE]
    calls = memory.list(ModelCallRecord, run_id=run.id)
    return {t.id: sum(1 for c in calls if c.task_id == t.id) for t in done}


def summaries(memory: SQLiteMemory, run: Run, kind: str) -> list[MetaReview]:
    return [m for m in memory.list(MetaReview, run_id=run.id) if m.kind == kind]


async def test_a_raised_run_does_new_work_within_the_new_limit(memory: SQLiteMemory) -> None:
    run = await stopped_run(memory)
    used, before = run.usage.cost_usd, calls_per_task(memory, run)
    raise_limit(memory, run)
    run = await new_supervisor(memory).execute(run.id)

    after = calls_per_task(memory, run)
    assert len(after) > len(before), "the run did more work"
    assert {task: after[task] for task in before} == before, "and repeated none"
    assert used < run.usage.cost_usd <= RAISED * (1 + OVERRUN_TOLERANCE)
    assert run.stop_reason == StopReason.BUDGET
    overviews = summaries(memory, run, OVERVIEW)
    assert len(overviews) == 2, "the first overview is kept"
    assert overviews[-1].iteration == run.iteration


async def test_a_stop_keeps_unreviewed_hypotheses_for_the_resume(
    memory: SQLiteMemory, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Spec 001 FR-014: only a completed run closes hypotheses that still await review."""
    write_overview = Supervisor._write_overview
    added: list[str] = []

    async def adding(self: Supervisor, state: _RunState) -> None:
        if not added:
            added.append(steering.add_hypothesis(memory, state.run.id, summary="Added late").id)
        await write_overview(self, state)

    monkeypatch.setattr(Supervisor, "_write_overview", adding)
    run = await stopped_run(memory)
    [late] = added

    def reviews() -> list[AgentTask]:
        tasks = memory.list(AgentTask, run_id=run.id)
        return [t for t in tasks if t.payload.get("hypothesis_id") == late]

    assert memory.get(Hypothesis, late).status == HypothesisStatus.NEW
    assert [t.status for t in reviews()] == [TaskStatus.QUEUED]

    raise_limit(memory, run)
    run = await new_supervisor(memory).execute(run.id)
    assert reviews()[0].status == TaskStatus.DONE
    assert [r for r in memory.list(Review, run_id=run.id) if r.hypothesis_id == late]


def closing_state(memory: SQLiteMemory, run: Run) -> _RunState:
    return _RunState(
        run=run,
        goal=memory.get(ResearchGoal, run.goal_id),
        plans=check_capabilities(run.config),
        queue=TaskQueue(memory, run.id),
        budget=BudgetTracker(run.config.budget, run.usage),
    )


@pytest.mark.parametrize("new_results", [True, False])
async def test_stopping_again_in_the_same_iteration_summarizes_only_new_results(
    memory: SQLiteMemory, new_results: bool
) -> None:
    run = await stopped_run(memory)
    raised = raise_limit(memory, run)
    if new_results:
        ranked = next(
            h for h in memory.list(Hypothesis, run_id=run.id) if h.status == HypothesisStatus.RANKED
        )
        memory.put(
            Review(
                run_id=run.id,
                hypothesis_id=ranked.id,
                reviewer=Reviewer.REFLECTION,
                iteration=run.iteration,
                kind=ReviewKind.FULL,
                verdict=ReviewVerdict.PASS,
                critique="New since the raise.",
                created_at=raised.created_at + timedelta(microseconds=1),
            )
        )
    before = {k: len(summaries(memory, run, k)) for k in (FEEDBACK, OVERVIEW)}
    supervisor, state = new_supervisor(memory), closing_state(memory, run)
    for _ in range(2):  # the second round finds them up to date
        await supervisor._write_final_feedback(state)
        await supervisor._write_overview(state)
    after = {k: len(summaries(memory, run, k)) for k in (FEEDBACK, OVERVIEW)}
    assert after == {k: n + int(new_results) for k, n in before.items()}


async def test_the_worker_continues_a_raised_run_and_records_the_raise(tmp_path: Path) -> None:
    team = Team(LocalBlobStore(tmp_path / "bucket"), seed_admins=["boss@lab.eu"])
    launcher = RecordingLauncher()
    meta = new_run(team, max_cost_usd=FIRST, max_iterations=50)
    meta = await worker(team, tmp_path, launcher).run_segment(meta.id)
    assert meta.state == HostedState.STOPPED and meta.run_id is not None
    raised = BudgetRaise(run_id=meta.run_id, previous_usd=FIRST, new_usd=RAISED, by="ann@lab.eu")

    def resume(m) -> None:  # type: ignore[no-untyped-def]
        m.budget = m.budget.model_copy(update={"max_cost_usd": RAISED})
        m.budget_raises.append(raised)
        m.state = HostedState.QUEUED

    team.update_run(meta.id, resume)
    meta = await worker(team, tmp_path / "w2", launcher).run_segment(meta.id)
    assert meta.state == HostedState.STOPPED
    memory = workspace(team, tmp_path / "after", meta)
    assert memory is not None and meta.run_id is not None
    run = memory.get(Run, meta.run_id)
    assert run.config.budget.max_cost_usd == RAISED
    assert FIRST * (1 + OVERRUN_TOLERANCE) < run.usage.cost_usd <= RAISED * (1 + OVERRUN_TOLERANCE)
    kept = memory.list(BudgetRaise, run_id=run.id)
    assert [(r.id, r.created_at) for r in kept] == [(raised.id, raised.created_at)]
    assert any(
        t.agent != AgentName.META_REVIEW and t.created_at > raised.created_at
        for t in memory.list(AgentTask, run_id=run.id)
    )
