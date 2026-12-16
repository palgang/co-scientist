"""User Story 3 end to end: pause a run, steer it as the scientist, resume (FR-016, SC-006)."""

from __future__ import annotations

from co_scientist import steering
from co_scientist.config import parse_config
from co_scientist.memory.sqlite_store import SQLiteMemory
from co_scientist.models.control import RunControl
from co_scientist.models.goal import ResearchGoal
from co_scientist.models.hypothesis import (
    Hypothesis,
    HypothesisAuthor,
    HypothesisStatus,
    ScientistMark,
)
from co_scientist.models.review import Reviewer, ReviewVerdict
from co_scientist.models.run import Budget, RunStatus
from co_scientist.models.telemetry import AgentTask, ModelCallRecord, TaskStatus
from co_scientist.models.tournament import TournamentMatch
from co_scientist.providers.registry import ProviderRegistry
from co_scientist.supervisor.supervisor import Supervisor
from tests.fixtures.scripted import ScriptedScientist
from tests.fixtures.stub_servers import stub_server

NOTE = "SCIENTIST-NOTE: favour mechanisms with a direct transport assay"


def app_for(url: str):  # type: ignore[no-untyped-def]
    return parse_config(
        {
            "models": {
                "opus": {"provider": "anthropic", "model": "claude-opus-5-5", "base_url": url}
            },
            "agents": {"default": "opus"},
            "literature": {"source": "builtin"},
        },
        "us3.toml",
    )


async def test_pause_steer_and_resume(memory: SQLiteMemory) -> None:
    scientist = ScriptedScientist()
    with stub_server(scientist, "anthropic") as server:
        app = app_for(server.url)
        run_id = ""
        asked = False

        def on_event(message: str) -> None:
            # The scientist asks for a pause once the tournament has begun.
            nonlocal asked
            if not asked and "entered the tournament" in message:
                asked = True
                steering.request_pause(memory, run_id)

        supervisor = Supervisor(memory, ProviderRegistry(app.profiles), on_event=on_event, seed=5)
        goal = await supervisor.screen(ResearchGoal(text="Explain nutrient uptake"), app)
        run = await supervisor.plan_run(
            goal, app, Budget(max_iterations=2), concurrency=2, hypotheses_per_iteration=4
        )
        run_id = run.id

        paused = await supervisor.execute(run.id)
        assert paused.status == RunStatus.PAUSED
        tasks = memory.list(AgentTask, run_id=run.id)
        assert not [t for t in tasks if t.status == TaskStatus.RUNNING]
        done_before = {t.id: t.attempts for t in tasks if t.status == TaskStatus.DONE}
        assert done_before
        calls_before = memory.list(ModelCallRecord, run_id=run.id)
        tokens_before = paused.usage.tokens

        # Steer the paused run: a hypothesis, a review and a rejection.
        mine = steering.add_hypothesis(
            memory, run.id, "Transporter phosphorylation gates uptake.", title="Hypothesis 0"
        )
        agent_hyps = [h for h in memory.list(Hypothesis, run_id=run.id) if h.id != mine.id]
        reviewed, rejected = agent_hyps[0], agent_hyps[1]
        review, control = steering.add_review(memory, reviewed.id, ReviewVerdict.PASS, NOTE)
        assert control is None and review.reviewer == Reviewer.SCIENTIST
        outcome = steering.mark(memory, rejected.id, ScientistMark.REJECTED)
        assert outcome.handled_at is not None, "a paused run applies the mark at once"

        finished = await supervisor.execute(run.id)

    assert finished.status == RunStatus.COMPLETED
    assert finished.usage.tokens > tokens_before, "usage carries over across the pause"

    # The scientist's hypothesis was reviewed and rated in the tournament.
    mine = memory.get(Hypothesis, mine.id)
    assert mine.author == HypothesisAuthor.SCIENTIST
    assert mine.status == HypothesisStatus.RANKED and mine.matches_played >= 1

    # The review reached the meta-review.
    feedback_prompts = [p for a, p in scientist.prompts if a == "meta_review_feedback"]
    assert any(NOTE in p for p in feedback_prompts)

    # The rejected hypothesis left the tournament and played no match afterwards.
    rejected = memory.get(Hypothesis, rejected.id)
    assert rejected.status == HypothesisStatus.REJECTED
    assert rejected.scientist_mark == ScientistMark.REJECTED
    after = [
        m
        for m in memory.list(TournamentMatch, run_id=run.id)
        if rejected.id in (m.a_id, m.b_id) and m.created_at > outcome.created_at
    ]
    assert not after

    # SC-006: no finished task ran again, and no call was charged to one.
    tasks = {t.id: t for t in memory.list(AgentTask, run_id=run.id)}
    for task_id, attempts in done_before.items():
        assert tasks[task_id].status == TaskStatus.DONE
        assert tasks[task_id].attempts == attempts
    calls_after = memory.list(ModelCallRecord, run_id=run.id)
    before_ids = {c.id for c in calls_before}
    assert not [c for c in calls_after if c.id not in before_ids and c.task_id in done_before]


async def test_marks_reach_an_executing_run_through_controls(memory: SQLiteMemory) -> None:
    scientist = ScriptedScientist()
    with stub_server(scientist, "anthropic") as server:
        app = app_for(server.url)
        run_id = ""
        marked: list[str] = []

        def on_event(message: str) -> None:
            # After a match the pool is saved, so there is a ranked hypothesis to mark.
            if marked or not message.startswith("ranking:"):
                return
            ranked = [
                h
                for h in memory.list(Hypothesis, run_id=run_id)
                if h.status == HypothesisStatus.RANKED
            ]
            control = steering.mark(memory, ranked[0].id, ScientistMark.PREFERRED)
            assert control.handled_at is None, "a running run gets the mark as a control"
            marked.append(ranked[0].id)

        supervisor = Supervisor(memory, ProviderRegistry(app.profiles), on_event=on_event, seed=9)
        goal = await supervisor.screen(ResearchGoal(text="Explain nutrient uptake"), app)
        run = await supervisor.plan_run(
            goal, app, Budget(max_iterations=1), concurrency=2, hypotheses_per_iteration=4
        )
        run_id = run.id
        finished = await supervisor.execute(run.id)

    assert finished.status == RunStatus.COMPLETED
    preferred = memory.get(Hypothesis, marked[0])
    assert preferred.scientist_mark == ScientistMark.PREFERRED
    controls = memory.list(RunControl, run_id=run.id)
    assert controls and all(c.handled_at is not None for c in controls)
    assert controls[0].outcome == "marked preferred"


async def test_a_control_written_during_finalization_is_not_stranded(
    memory: SQLiteMemory,
) -> None:
    """The run is still RUNNING while it writes its overview, so a control can land there.

    The writer sees a run that is not terminal and defers the control. Nothing would apply it
    afterwards, because a finished run never executes again, so finalization drains them.
    """
    scientist = ScriptedScientist()
    marked: list[str] = []

    with stub_server(scientist, "anthropic") as server:
        app = app_for(server.url)
        supervisor = Supervisor(memory, ProviderRegistry(app.profiles), seed=11)
        write_overview = supervisor._write_overview

        async def steered(state):  # type: ignore[no-untyped-def]
            # The scientist marks a hypothesis while the overview is being written, which is
            # the window where the run is still RUNNING but will never execute again.
            pool = [
                h
                for h in memory.list(Hypothesis, run_id=state.run.id)
                if h.status == HypothesisStatus.RANKED
            ]
            if pool and not marked:
                control = steering.mark(memory, pool[0].id, ScientistMark.REJECTED)
                assert control.handled_at is None, "the control should be deferred, not applied"
                marked.append(pool[0].id)
            await write_overview(state)

        supervisor._write_overview = steered  # type: ignore[method-assign]
        goal = await supervisor.screen(ResearchGoal(text="Explain nutrient uptake"), app)
        run = await supervisor.plan_run(
            goal, app, Budget(max_iterations=1), concurrency=2, hypotheses_per_iteration=4
        )
        run = await supervisor.execute(run.id)

    assert run.status == RunStatus.COMPLETED
    assert marked, "the run produced no ranked hypothesis to mark"
    assert steering.pending_controls(memory, run.id) == []
    assert memory.get(Hypothesis, marked[0]).scientist_mark == ScientistMark.REJECTED


async def test_a_hypothesis_added_while_the_run_finishes_is_closed_not_stranded(
    memory: SQLiteMemory,
) -> None:
    """The overview is written outside the terminal lock, so an add can land during it.

    A finished run never executes again, so the hypothesis would sit NEW with a queued review
    for good. It is closed with a reason as part of the terminal transaction instead.
    """
    scientist = ScriptedScientist()
    added: list[str] = []

    with stub_server(scientist, "anthropic") as server:
        app = app_for(server.url)
        supervisor = Supervisor(memory, ProviderRegistry(app.profiles), seed=12)
        write_overview = supervisor._write_overview

        async def steered(state):  # type: ignore[no-untyped-def]
            if not added:
                h = steering.add_hypothesis(
                    memory, state.run.id, summary="A hypothesis added at the very end"
                )
                added.append(h.id)
            await write_overview(state)

        supervisor._write_overview = steered  # type: ignore[method-assign]
        goal = await supervisor.screen(ResearchGoal(text="Explain nutrient uptake"), app)
        run = await supervisor.plan_run(
            goal, app, Budget(max_iterations=1), concurrency=2, hypotheses_per_iteration=4
        )
        run = await supervisor.execute(run.id)

    assert run.status == RunStatus.COMPLETED
    assert added
    closed = memory.get(Hypothesis, added[0])
    assert closed.status == HypothesisStatus.REJECTED
    assert closed.status_reason == "the run finished before this hypothesis could be reviewed"
    # Nothing is left queued on a run that will never execute again.
    queued = [t for t in memory.list(AgentTask, run_id=run.id) if t.status == TaskStatus.QUEUED]
    assert queued == []
