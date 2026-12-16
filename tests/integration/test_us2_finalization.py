"""Supervisor scheduling and finalization edges from the PR 2 review (FR-006, FR-009, FR-010,
FR-011, FR-012, FR-014, SC-005)."""

from __future__ import annotations

import asyncio

import pytest

from co_scientist.agents.meta_review import FEEDBACK, OVERVIEW, MetaReviewAgent
from co_scientist.config import parse_config
from co_scientist.memory.sqlite_store import SQLiteMemory
from co_scientist.models.base import AgentName
from co_scientist.models.goal import ResearchGoal, SafetyVerdict
from co_scientist.models.hypothesis import Hypothesis, HypothesisStatus, Provenance
from co_scientist.models.run import Budget, Run, RunConfiguration, RunStatus, StopReason
from co_scientist.models.telemetry import AgentTask, TaskStatus
from co_scientist.models.tournament import MetaReview
from co_scientist.providers.registry import ProviderRegistry
from co_scientist.supervisor.budget import OVERRUN_TOLERANCE, BudgetTracker
from co_scientist.supervisor.supervisor import Supervisor, _RunState
from co_scientist.supervisor.task_queue import TaskQueue
from tests.fixtures.scripted import ScriptedScientist
from tests.fixtures.stub_servers import stub_server


def _app(url: str):  # type: ignore[no-untyped-def]
    return parse_config(
        {
            "models": {
                "opus": {"provider": "anthropic", "model": "claude-opus-5-5", "base_url": url}
            },
            "agents": {"default": "opus"},
            "literature": {"source": "builtin"},
        },
        "t.toml",
    )


async def _plan(supervisor: Supervisor, app, budget: Budget) -> Run:  # type: ignore[no-untyped-def]
    goal = await supervisor.screen(ResearchGoal(text="Explain stress-induced nutrient uptake"), app)
    return await supervisor.plan_run(goal, app, budget, concurrency=3, hypotheses_per_iteration=4)


# finalization ----------------------------------------------------------------
async def test_budget_stop_writes_feedback_and_overview_within_budget(
    memory: SQLiteMemory,
) -> None:
    limit = 12_000
    with stub_server(ScriptedScientist(), "anthropic") as server:
        app = _app(server.url)
        supervisor = Supervisor(memory, ProviderRegistry(app.profiles), seed=3)
        run = await _plan(supervisor, app, Budget(max_tokens=limit, max_iterations=3))
        run = await supervisor.execute(run.id)

    assert run.stop_reason == StopReason.BUDGET
    assert run.usage.tokens <= limit * (1 + OVERRUN_TOLERANCE)
    metas = memory.list(MetaReview, run_id=run.id)
    feedback = [m.iteration for m in metas if m.kind == FEEDBACK]
    assert run.iteration in feedback, "the unfinished iteration still gets its feedback"
    overviews = [m for m in metas if m.kind == OVERVIEW]
    assert len(overviews) == 1
    assert overviews[0].content == "Scripted research overview.", "model-written, from reserve"
    # Nothing was left running when the summaries were written.
    assert not [t for t in memory.list(AgentTask, run_id=run.id) if t.status == TaskStatus.RUNNING]


async def test_overview_falls_back_to_a_plain_summary_without_budget(
    memory: SQLiteMemory,
) -> None:
    with stub_server(ScriptedScientist(), "anthropic") as server:
        app = _app(server.url)
        supervisor = Supervisor(memory, ProviderRegistry(app.profiles), seed=3)
        run = await _plan(supervisor, app, Budget(max_tokens=6_000, max_iterations=3))
        state = _state(memory, run)
        for i in range(2):
            _ranked(memory, run, f"Leader {i}", 1300.0 - i)
        state.budget.finish("warm", "meta_review", 100_000, 0.0)  # far over what is left
        await supervisor._write_overview(state)

    overview = next(m for m in memory.list(MetaReview, run_id=run.id) if m.kind == OVERVIEW)
    assert "Leader 0" in overview.content and "without a synthesis" in overview.content


async def test_resume_after_interrupted_overview_does_not_start_another_iteration(
    memory: SQLiteMemory, monkeypatch: pytest.MonkeyPatch
) -> None:
    original = MetaReviewAgent.run
    interrupted = False

    async def interrupt_overview(self, task, ctx):  # type: ignore[no-untyped-def]
        nonlocal interrupted
        if task.payload.get("kind") == OVERVIEW and not interrupted:
            interrupted = True
            raise asyncio.CancelledError
        return await original(self, task, ctx)

    monkeypatch.setattr(MetaReviewAgent, "run", interrupt_overview)
    with stub_server(ScriptedScientist(), "anthropic") as server:
        app = _app(server.url)
        supervisor = Supervisor(memory, ProviderRegistry(app.profiles), seed=5)
        run = await _plan(supervisor, app, Budget(max_iterations=1))
        with pytest.raises(asyncio.CancelledError):
            await supervisor.execute(run.id)
        assert memory.get(Run, run.id).status == RunStatus.PAUSED

        def generation_tasks() -> int:
            tasks = memory.list(AgentTask, run_id=run.id)
            return len([t for t in tasks if t.agent == AgentName.GENERATION])

        before = generation_tasks()
        run = await supervisor.execute(run.id)

    assert run.status == RunStatus.COMPLETED
    assert run.stop_reason == StopReason.MAX_ITERATIONS
    assert run.iteration == 1
    assert generation_tasks() == before, "no second iteration was scheduled"
    overviews = [m for m in memory.list(MetaReview, run_id=run.id) if m.kind == OVERVIEW]
    assert len(overviews) == 1


# scheduling ------------------------------------------------------------------
def _state(memory: SQLiteMemory, run: Run) -> _RunState:
    goal = memory.get(ResearchGoal, run.goal_id)
    return _RunState(
        run=run,
        goal=goal,
        plans={},
        queue=TaskQueue(memory, run.id),
        budget=BudgetTracker(run.config.budget, run.usage),
    )


def _bare_run(memory: SQLiteMemory, **config: object) -> Run:
    goal = ResearchGoal(text="Explain X", safety_verdict=SafetyVerdict.ALLOWED)
    memory.put(goal)
    run = Run(
        goal_id=goal.id,
        config=RunConfiguration(
            goal_id=goal.id,
            budget=Budget(max_tokens=10_000_000),
            default_model="opus",
            hypotheses_per_iteration=1,
            **config,  # type: ignore[arg-type]
        ),
    )
    memory.put(run)
    return run


def _ranked(memory: SQLiteMemory, run: Run, title: str, elo: float, played: int = 0) -> Hypothesis:
    h = Hypothesis(
        run_id=run.id,
        title=title,
        summary=f"{title} mechanism",
        status=HypothesisStatus.RANKED,
        elo=elo,
        matches_played=played,
        provenance=Provenance(agent=AgentName.GENERATION, method="debate"),
    )
    memory.put(h)
    return h


def _queued(memory: SQLiteMemory, run: Run, agent: AgentName) -> list[AgentTask]:
    return [
        t
        for t in memory.list(AgentTask, run_id=run.id)
        if t.agent == agent and t.status == TaskStatus.QUEUED
    ]


def test_running_proximity_holds_evolution_and_ranking(memory: SQLiteMemory) -> None:
    run = _bare_run(memory)
    state = _state(memory, run)
    supervisor = Supervisor(memory, ProviderRegistry({}))
    for i in range(3):
        _ranked(memory, run, f"H{i}", 1200.0, played=5)
    supervisor._schedule(state, {})
    [proximity] = _queued(memory, run, AgentName.PROXIMITY)
    state.queue.claim(proximity)  # now running
    supervisor._schedule(state, {})
    assert not _queued(memory, run, AgentName.EVOLUTION)
    assert not _queued(memory, run, AgentName.RANKING)
    state.queue.complete(proximity)
    supervisor._schedule(state, {})
    assert _queued(memory, run, AgentName.EVOLUTION)


def test_evolution_waits_for_the_first_ranking_round(memory: SQLiteMemory) -> None:
    run = _bare_run(memory)
    state = _state(memory, run)
    supervisor = Supervisor(memory, ProviderRegistry({}))
    hyps = [_ranked(memory, run, f"H{i}", 1200.0) for i in range(3)]
    state.clustered.update(h.id for h in hyps)
    assert not supervisor._schedule_evolution(state, capacity=3)
    for h in hyps:
        h.matches_played = run.config.min_matches_per_hypothesis
        memory.put(h)
    assert supervisor._schedule_evolution(state, capacity=3)


async def test_convergence_ignores_history_from_before_a_leader_was_removed(
    memory: SQLiteMemory,
) -> None:
    run = _bare_run(memory, debate_top_k=2, convergence_window=3, deep_verification_top_k=0)
    state = _state(memory, run)
    supervisor = Supervisor(memory, ProviderRegistry({}))
    a = _ranked(memory, run, "A", 1400.0, played=5)
    b = _ranked(memory, run, "B", 1300.0, played=5)
    _ranked(memory, run, "C", 1200.0, played=5)
    state.top_history = [[a.id, b.id]] * 3
    memory.put(MetaReview(run_id=run.id, iteration=0, kind=FEEDBACK, content="done"))
    a.transition(HypothesisStatus.REJECTED, "failed deep verification")
    memory.put(a)
    ended = await supervisor._round_complete(state)
    assert not ended, "the stable history described a leaderboard that no longer exists"
    assert run.status != RunStatus.COMPLETED


async def test_drain_returns_unfinished_work_to_the_queue(memory: SQLiteMemory) -> None:
    run = _bare_run(memory)
    state = _state(memory, run)
    supervisor = Supervisor(memory, ProviderRegistry({}))
    task = state.queue.enqueue(AgentName.REFLECTION, {"hypothesis_id": "hyp_x", "kind": "full"})
    state.queue.claim(task)
    assert state.budget.can_start(task.id, "reflection")

    async def forever():  # type: ignore[no-untyped-def]
        await asyncio.sleep(3600)

    fut = asyncio.create_task(forever())
    in_flight = {fut: task}
    await supervisor._drain(state, in_flight)  # type: ignore[arg-type]
    assert fut.cancelled()
    assert not in_flight
    assert memory.get(AgentTask, task.id).status == TaskStatus.QUEUED
