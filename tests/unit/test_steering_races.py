"""The two-process handoff between a scientist steering a run and the run itself (US3).

A run executes in one process while the scientist steers it from another, so a check followed
by a write cannot be made safe by checking again: the window only gets smaller. Both sides take
the workspace's write lock for the sequence instead, and these tests pin that down.
"""

from __future__ import annotations

import threading
import time

import pytest

from co_scientist import steering
from co_scientist.memory.sqlite_store import SQLiteMemory
from co_scientist.models.base import AgentName
from co_scientist.models.control import RunControl
from co_scientist.models.goal import ResearchGoal, SafetyVerdict
from co_scientist.models.hypothesis import Hypothesis, HypothesisStatus, ScientistMark
from co_scientist.models.review import Review, ReviewVerdict
from co_scientist.models.run import Budget, Run, RunConfiguration, RunStatus
from co_scientist.models.telemetry import AgentTask, TaskStatus
from co_scientist.steering import SteeringError
from co_scientist.supervisor.task_queue import TaskQueue


def _running_run(memory: SQLiteMemory, status: RunStatus = RunStatus.RUNNING) -> Run:
    goal = ResearchGoal(text="Explain X", safety_verdict=SafetyVerdict.ALLOWED)
    memory.put(goal)
    run = Run(
        goal_id=goal.id,
        status=status,
        config=RunConfiguration(
            goal_id=goal.id, budget=Budget(max_iterations=1), default_model="opus"
        ),
    )
    memory.put(run)
    return run


def test_a_transaction_serialises_writers_across_connections(tmp_path) -> None:  # type: ignore[no-untyped-def]
    """Two handles on one workspace are two processes, as the CLI and a run are."""
    db = tmp_path / "m.db"
    writer = SQLiteMemory(db)
    other = SQLiteMemory(db)
    run = _running_run(writer)
    order: list[str] = []

    def complete_the_run() -> None:
        # Blocks until the transaction below commits, which is the guarantee being tested.
        fresh = other.get(Run, run.id)
        fresh.status = RunStatus.COMPLETED
        other.put(fresh)
        order.append("completed")

    with writer.transaction():
        assert writer.get(Run, run.id).status == RunStatus.RUNNING
        thread = threading.Thread(target=complete_the_run)
        thread.start()
        time.sleep(0.2)
        assert order == [], "the other process wrote inside the transaction"
        control = RunControl(run_id=run.id, action=steering.ControlAction.PAUSE)
        writer.put(control)
        order.append("control")
    thread.join(timeout=10)

    assert order == ["control", "completed"]
    writer.close()
    other.close()


def test_a_hypothesis_is_not_added_to_a_finished_run(tmp_path) -> None:  # type: ignore[no-untyped-def]
    """A finished run never executes again, so nothing would review or rank it."""
    memory = SQLiteMemory(tmp_path / "m.db")
    run = _running_run(memory, RunStatus.COMPLETED)

    with pytest.raises(SteeringError) as info:
        steering.add_hypothesis(memory, run.id, summary="A late hypothesis")
    assert "completed" in str(info.value)

    # The check and the writes are one transaction, so a refusal leaves nothing behind.
    assert memory.list(Hypothesis, run_id=run.id) == []
    assert memory.list(AgentTask, run_id=run.id) == []


def test_a_pause_is_refused_on_a_finished_run(tmp_path) -> None:  # type: ignore[no-untyped-def]
    memory = SQLiteMemory(tmp_path / "m.db")
    run = _running_run(memory, RunStatus.COMPLETED)

    with pytest.raises(SteeringError) as info:
        steering.request_pause(memory, run.id)
    assert "only a running run can pause" in str(info.value)
    assert memory.list(RunControl, run_id=run.id) == []


def test_an_unsafe_review_on_a_finished_run_is_applied_by_the_writer(tmp_path) -> None:  # type: ignore[no-untyped-def]
    """Withholding cannot wait for a run that will not execute again (FR-021)."""
    memory = SQLiteMemory(tmp_path / "m.db")
    run = _running_run(memory, RunStatus.PAUSED)
    h = steering.add_hypothesis(memory, run.id, summary="Possibly unsafe")
    run = memory.get(Run, run.id)
    run.status = RunStatus.COMPLETED
    memory.put(run)

    _, control = steering.add_review(memory, h.id, ReviewVerdict.UNSAFE, critique="unsafe")

    assert control is not None and control.handled_at is not None
    assert memory.get(Hypothesis, h.id).status == HypothesisStatus.WITHHELD
    assert steering.pending_controls(memory, run.id) == []


def test_a_control_for_an_executing_run_is_left_for_the_supervisor(tmp_path) -> None:  # type: ignore[no-untyped-def]
    memory = SQLiteMemory(tmp_path / "m.db")
    run = _running_run(memory)
    h = steering.add_hypothesis(memory, run.id, summary="A hypothesis")

    control = steering.mark(memory, h.id, ScientistMark.PREFERRED)

    assert control.handled_at is None
    assert [c.id for c in steering.pending_controls(memory, run.id)] == [control.id]
    assert memory.get(Hypothesis, h.id).scientist_mark == ScientistMark.NONE


def test_rejecting_a_hypothesis_drops_its_queued_work(tmp_path) -> None:  # type: ignore[no-untyped-def]
    """A queued task is claimed without re-reading its hypothesis, so it must be dropped here."""
    memory = SQLiteMemory(tmp_path / "m.db")
    run = _running_run(memory, RunStatus.PAUSED)  # steerable, and nothing is executing
    h = steering.add_hypothesis(memory, run.id, summary="A hypothesis to reject")
    other = steering.add_hypothesis(memory, run.id, summary="A hypothesis to keep")
    queue = TaskQueue(memory, run.id)
    queue.enqueue(AgentName.RANKING, {"a_id": h.id, "b_id": other.id, "format": "single_turn"})
    queue.enqueue(
        AgentName.RANKING, {"a_id": other.id, "b_id": "hyp_OTHER", "format": "single_turn"}
    )

    control = steering.mark(memory, h.id, ScientistMark.REJECTED)

    assert "queued task(s) dropped" in (control.outcome or "")
    surviving = [t for t in memory.list(AgentTask, run_id=run.id) if t.status == TaskStatus.QUEUED]
    for task in surviving:
        assert h.id not in {str(task.payload.get(k)) for k in ("hypothesis_id", "a_id", "b_id")}
    assert len(surviving) == 2


def test_a_review_on_a_finished_run_says_nothing_will_read_it(tmp_path) -> None:  # type: ignore[no-untyped-def]
    memory = SQLiteMemory(tmp_path / "m.db")
    run = _running_run(memory)
    assert steering.informs_a_later_meta_review(memory, run.id) is True
    run.status = RunStatus.COMPLETED
    memory.put(run)
    assert steering.informs_a_later_meta_review(memory, run.id) is False


def test_a_task_the_scientist_cancelled_is_not_charged(tmp_path) -> None:  # type: ignore[no-untyped-def]
    """The supervisor chooses a task, then the scientist rejects its hypothesis.

    Claiming re-reads the task inside the write lock, so the cancellation stands instead of
    being overwritten with RUNNING, which would pay for a model call nobody wants.
    """
    memory = SQLiteMemory(tmp_path / "m.db")
    run = _running_run(memory, RunStatus.PAUSED)
    h = steering.add_hypothesis(memory, run.id, summary="A hypothesis to reject")
    queue = TaskQueue(memory, run.id)
    chosen = next(t for t in queue.queued() if t.payload.get("hypothesis_id") == h.id)

    steering.mark(memory, h.id, ScientistMark.REJECTED)

    assert queue.claim(chosen) is None
    assert memory.get(AgentTask, chosen.id).status == TaskStatus.FAILED


def test_an_unsafe_review_is_never_stored_without_its_control(tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """A review that withholds a hypothesis is useless on its own: the status-based tournament
    pool would keep ranking the hypothesis and paying for it."""
    memory = SQLiteMemory(tmp_path / "m.db")
    run = _running_run(memory)
    h = steering.add_hypothesis(memory, run.id, summary="Possibly unsafe")

    def die(*args: object, **kwargs: object) -> RunControl:
        raise RuntimeError("the process died before the control was written")

    monkeypatch.setattr(steering, "_defer_or_apply", die)
    with pytest.raises(RuntimeError):
        steering.add_review(memory, h.id, ReviewVerdict.UNSAFE, critique="unsafe")

    assert memory.list(Review, run_id=run.id) == []
    assert memory.list(RunControl, run_id=run.id) == []
