"""The steering writes race with a supervisor that may finish at any moment (US3).

Each test makes the run finish inside the write that the steering call is in the middle of,
which is exactly the window the status check cannot cover.
"""

from __future__ import annotations

import pytest

from co_scientist import steering
from co_scientist.memory.sqlite_store import SQLiteMemory
from co_scientist.models.base import AgentName, Record
from co_scientist.models.control import RunControl
from co_scientist.models.goal import ResearchGoal, SafetyVerdict
from co_scientist.models.hypothesis import Hypothesis, HypothesisStatus, ScientistMark
from co_scientist.models.review import ReviewVerdict
from co_scientist.models.run import Budget, Run, RunConfiguration, RunStatus
from co_scientist.models.telemetry import AgentTask, TaskStatus
from co_scientist.steering import SteeringError
from co_scientist.supervisor.task_queue import TaskQueue


def _running_run(memory: SQLiteMemory) -> Run:
    goal = ResearchGoal(text="Explain X", safety_verdict=SafetyVerdict.ALLOWED)
    memory.put(goal)
    run = Run(
        goal_id=goal.id,
        status=RunStatus.RUNNING,
        config=RunConfiguration(
            goal_id=goal.id, budget=Budget(max_iterations=1), default_model="opus"
        ),
    )
    memory.put(run)
    return run


def _finish_on(memory: SQLiteMemory, run: Run, kind: type[Record]) -> None:
    """Complete the run the moment a record of `kind` is written, as a supervisor would."""
    original = memory.put

    def put(record: Record) -> None:
        original(record)
        if isinstance(record, kind) and memory.get(Run, run.id).status == RunStatus.RUNNING:
            fresh = memory.get(Run, run.id)
            fresh.status = RunStatus.COMPLETED
            original(fresh)

    memory.put = put  # type: ignore[method-assign]


def test_a_hypothesis_added_as_the_run_ends_is_not_left_queued(tmp_path) -> None:  # type: ignore[no-untyped-def]
    memory = SQLiteMemory(tmp_path / "m.db")
    run = _running_run(memory)
    _finish_on(memory, run, Hypothesis)

    with pytest.raises(SteeringError) as info:
        steering.add_hypothesis(memory, run.id, summary="A late hypothesis")
    assert "finished while the hypothesis was being added" in str(info.value)

    hyps = memory.list(Hypothesis, run_id=run.id)
    assert [h.status for h in hyps] == [HypothesisStatus.REJECTED]
    # A task left queued on a finished run would never run and would muddy the task counts.
    assert [t.status for t in memory.list(AgentTask, run_id=run.id)] == [TaskStatus.FAILED]


def test_a_pause_requested_as_the_run_ends_is_closed_not_left_pending(tmp_path) -> None:  # type: ignore[no-untyped-def]
    memory = SQLiteMemory(tmp_path / "m.db")
    run = _running_run(memory)
    _finish_on(memory, run, RunControl)

    control = steering.request_pause(memory, run.id)

    assert control.handled_at is not None
    assert "ignored" in (control.outcome or "")
    assert steering.pending_controls(memory, run.id) == []


def test_an_unsafe_review_written_as_the_run_ends_still_withholds(tmp_path) -> None:  # type: ignore[no-untyped-def]
    memory = SQLiteMemory(tmp_path / "m.db")
    run = _running_run(memory)
    h = steering.add_hypothesis(memory, run.id, summary="Possibly unsafe")
    _finish_on(memory, run, RunControl)

    _, control = steering.add_review(memory, h.id, ReviewVerdict.UNSAFE, critique="unsafe")

    assert control is not None and control.handled_at is not None
    assert memory.get(Hypothesis, h.id).status == HypothesisStatus.WITHHELD


def test_a_hypothesis_reviewed_inside_the_race_window_is_not_clobbered(tmp_path) -> None:  # type: ignore[no-untyped-def]
    """The supervisor can claim and finish the review before the run-ended check runs."""
    memory = SQLiteMemory(tmp_path / "m.db")
    run = _running_run(memory)
    original = memory.put

    def put(record: Record) -> None:
        original(record)
        if isinstance(record, AgentTask) and record.status == TaskStatus.QUEUED:
            # The supervisor finishes the review, ranks the hypothesis, then the run ends.
            done = memory.get(AgentTask, record.id)
            done.status = TaskStatus.DONE
            original(done)
            h = memory.get(Hypothesis, str(record.payload["hypothesis_id"]))
            h.transition(HypothesisStatus.REVIEWED, "reviewed")
            h.transition(HypothesisStatus.RANKED, "entered the tournament")
            h.elo = 1200.0
            original(h)
            fresh = memory.get(Run, run.id)
            fresh.status = RunStatus.COMPLETED
            original(fresh)

    memory.put = put  # type: ignore[method-assign]
    h = steering.add_hypothesis(memory, run.id, summary="A hypothesis that gets reviewed in time")

    assert h.status == HypothesisStatus.RANKED
    assert memory.get(Hypothesis, h.id).status == HypothesisStatus.RANKED
    assert [t.status for t in memory.list(AgentTask, run_id=run.id)] == [TaskStatus.DONE]


def test_rejecting_a_hypothesis_drops_its_queued_work(tmp_path) -> None:  # type: ignore[no-untyped-def]
    """A queued task is claimed without re-reading its hypothesis, so it must be dropped here."""
    memory = SQLiteMemory(tmp_path / "m.db")
    run = _running_run(memory)
    run.status = RunStatus.PAUSED  # steerable, and nothing is executing
    memory.put(run)
    h = steering.add_hypothesis(memory, run.id, summary="A hypothesis to reject")
    other = steering.add_hypothesis(memory, run.id, summary="A hypothesis to keep")
    queue = TaskQueue(memory, run.id)
    queue.enqueue(AgentName.RANKING, {"a_id": h.id, "b_id": other.id, "format": "single_turn"})
    queue.enqueue(
        AgentName.RANKING, {"a_id": other.id, "b_id": "hyp_OTHER", "format": "single_turn"}
    )

    control = steering.mark(memory, h.id, ScientistMark.REJECTED)

    assert "queued task(s) dropped" in (control.outcome or "")
    surviving = {
        t.id: t for t in memory.list(AgentTask, run_id=run.id) if t.status == TaskStatus.QUEUED
    }
    for task in surviving.values():
        assert h.id not in {str(task.payload.get(k)) for k in ("hypothesis_id", "a_id", "b_id")}
    # The other hypothesis keeps its own review and its unrelated match.
    assert len(surviving) == 2


def test_a_review_on_a_finished_run_says_nothing_will_read_it(tmp_path) -> None:  # type: ignore[no-untyped-def]
    memory = SQLiteMemory(tmp_path / "m.db")
    run = _running_run(memory)
    h = steering.add_hypothesis(memory, run.id, summary="A hypothesis")
    assert steering.informs_a_later_meta_review(memory, run.id) is True
    run = memory.get(Run, run.id)
    run.status = RunStatus.COMPLETED
    memory.put(run)
    assert steering.informs_a_later_meta_review(memory, run.id) is False
    # An unsafe verdict still takes effect on a finished run: the writer applies it.
    _, control = steering.add_review(memory, h.id, ReviewVerdict.UNSAFE, critique="unsafe")
    assert control is not None and control.handled_at is not None
    assert memory.get(Hypothesis, h.id).status == HypothesisStatus.WITHHELD
