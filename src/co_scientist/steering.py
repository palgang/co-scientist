"""Scientist steering: hypotheses, reviews, marks and pause (FR-016, User Story 3).

These functions are what the CLI calls. New records (a scientist's hypothesis, a review) are
written directly: nothing else writes them, and the supervisor picks them up through the
persisted task queue. Changes to records the supervisor is also writing go through
`RunControl` while the run is executing, so the two processes never overwrite each other.
"""

from __future__ import annotations

from co_scientist.memory.store import ContextMemory
from co_scientist.models.base import AgentName, utcnow
from co_scientist.models.control import ControlAction, RunControl
from co_scientist.models.hypothesis import (
    Hypothesis,
    HypothesisAuthor,
    HypothesisStatus,
    Provenance,
    ScientistMark,
)
from co_scientist.models.review import Review, Reviewer, ReviewKind, ReviewVerdict
from co_scientist.models.run import Run, RunStatus
from co_scientist.models.telemetry import TaskStatus
from co_scientist.supervisor.task_queue import TaskQueue

# A scientist's hypothesis is reviewed before anything else in the queue.
SCIENTIST_PRIORITY = 4
# A run in one of these states will not execute again, so nothing would apply a pending control.
TERMINAL = {RunStatus.COMPLETED, RunStatus.REFUSED}
STEERABLE = {RunStatus.DRAFT, RunStatus.RUNNING, RunStatus.PAUSED, RunStatus.STOPPED}


class SteeringError(ValueError):
    """The request cannot be applied to this run or hypothesis."""


def _steerable(memory: ContextMemory, run_id: str) -> Run:
    run = memory.get(Run, run_id)
    if run.status not in STEERABLE:
        raise SteeringError(
            f"run {run.id} is {run.status.value}; only draft, running, paused or stopped runs "
            "accept new hypotheses and marks"
        )
    return run


def _apply_now(memory: ContextMemory, control: RunControl) -> RunControl:
    control.outcome = apply_control(memory, control)
    control.handled_at = utcnow()
    memory.put(control)
    return control


def _defer_or_apply(memory: ContextMemory, run: Run, control: RunControl) -> RunControl:
    """Hand the change to an executing supervisor, or apply it now.

    Reading the run's status and acting on it is one transaction. A finished run never executes
    again, so a control stored just after the run ended would never be applied by anyone; the
    transaction is what rules that out, rather than a re-check that only narrows the window.
    The supervisor's own finalization takes the same lock, so exactly one of the two happens
    first and the other sees it.
    """
    with memory.transaction():
        if memory.get(Run, run.id).status != RunStatus.RUNNING:
            return _apply_now(memory, control)
        memory.put(control)
        return control


def add_hypothesis(
    memory: ContextMemory,
    run_id: str,
    summary: str,
    rationale: str = "",
    experiment: str = "",
    title: str = "",
) -> Hypothesis:
    """Add the scientist's own hypothesis. It is reviewed like any other, then competes."""
    if not summary.strip():
        raise SteeringError("a hypothesis needs a summary")
    h = Hypothesis(
        run_id=run_id,
        title=title.strip(),
        summary=summary.strip(),
        rationale=rationale.strip(),
        experiment=experiment.strip(),
        author=HypothesisAuthor.SCIENTIST,
        provenance=Provenance(method="scientist"),
    )
    # The status check and both writes are one transaction. Otherwise the run can finish in
    # between and the hypothesis is stranded: a finished run never executes again, so nothing
    # would ever review or rank it, and its reflection task would sit in the queue for good.
    with memory.transaction():
        run = _steerable(memory, run_id)
        memory.put(h)
        TaskQueue(memory, run.id).enqueue(
            AgentName.REFLECTION,
            {"hypothesis_id": h.id, "kind": ReviewKind.INITIAL.value},
            priority=SCIENTIST_PRIORITY,
        )
    return h


def informs_a_later_meta_review(memory: ContextMemory, run_id: str) -> bool:
    """Will anything still read a review of this run?

    A finished run never executes again, so a review written after it ended is a record on the
    hypothesis and nothing more. An unsafe verdict still takes effect, because withholding is
    applied by the writer, not by the run.
    """
    return memory.get(Run, run_id).status not in TERMINAL


def add_review(
    memory: ContextMemory,
    hypothesis_id: str,
    verdict: ReviewVerdict,
    critique: str = "",
    scores: dict[str, int] | None = None,
) -> tuple[Review, RunControl | None]:
    """Store the scientist's review. It feeds the next meta-review; an `unsafe` verdict also
    withholds the hypothesis (FR-021)."""
    h = memory.get(Hypothesis, hypothesis_id)
    run = memory.get(Run, h.run_id)
    if run.status == RunStatus.REFUSED:
        raise SteeringError(f"run {run.id} was refused by the safety screen")
    review = Review(
        run_id=run.id,
        hypothesis_id=h.id,
        reviewer=Reviewer.SCIENTIST,
        kind=ReviewKind.SCIENTIST,
        verdict=verdict,
        critique=critique.strip(),
        scores=scores or {},
    )
    if verdict != ReviewVerdict.UNSAFE:
        memory.put(review)
        return review, None

    # An unsafe review and the control that withholds its hypothesis are committed together.
    # In between, the hypothesis is still ranked and the tournament pool goes by status, so a
    # running supervisor could schedule and pay for work on it; and a process that died in that
    # gap would leave the review stored with nothing to act on it.
    control = RunControl(
        run_id=run.id,
        action=ControlAction.SCIENTIST_REVIEW,
        payload={"review_id": review.id},
    )
    with memory.transaction():
        memory.put(review)
        return review, _defer_or_apply(memory, run, control)


def mark(memory: ContextMemory, hypothesis_id: str, value: ScientistMark) -> RunControl:
    """Mark a hypothesis preferred or rejected.

    Preferred: first in line for a match slot, counted among the leaders when choosing the
    debate format, and the first choice of parent to evolve. Rejected: out of the tournament.
    """
    h = memory.get(Hypothesis, hypothesis_id)
    run = _steerable(memory, h.run_id)
    if value == ScientistMark.PREFERRED and h.status in (
        HypothesisStatus.REJECTED,
        HypothesisStatus.WITHHELD,
    ):
        raise SteeringError(
            f"hypothesis {h.id} is {h.status.value} and cannot rejoin the tournament"
        )
    control = RunControl(
        run_id=run.id,
        action=ControlAction.MARK,
        payload={"hypothesis_id": h.id, "mark": value.value},
    )
    return _defer_or_apply(memory, run, control)


def request_pause(memory: ContextMemory, run_id: str) -> RunControl:
    """Ask an executing run to pause once its in-flight tasks finish."""
    with memory.transaction():
        run = memory.get(Run, run_id)
        if run.status != RunStatus.RUNNING:
            raise SteeringError(f"run {run.id} is {run.status.value}; only a running run can pause")
        control = RunControl(run_id=run.id, action=ControlAction.PAUSE)
        memory.put(control)
        return control


def pending_controls(memory: ContextMemory, run_id: str) -> list[RunControl]:
    controls = [c for c in memory.list(RunControl, run_id=run_id) if c.handled_at is None]
    return sorted(controls, key=lambda c: (c.created_at, c.id))


def apply_control(memory: ContextMemory, control: RunControl) -> str:
    """Apply a mark or a scientist review's effect. Returns what happened, for the record.

    Pause is handled by the supervisor itself.
    """
    if control.action == ControlAction.MARK:
        return _apply_mark(
            memory, str(control.payload["hypothesis_id"]), ScientistMark(control.payload["mark"])
        )
    if control.action == ControlAction.SCIENTIST_REVIEW:
        return _apply_review(memory, str(control.payload["review_id"]))
    raise SteeringError(f"{control.action.value} is applied by the supervisor")


def _cancel_queued_work(memory: ContextMemory, h: Hypothesis, reason: str) -> int:
    """Drop queued tasks about a hypothesis that has left the tournament.

    A queued task is claimed without re-reading the hypothesis, so without this a rejected or
    withheld hypothesis still buys model calls whose results are then discarded. A task already
    running cannot be stopped from here; the supervisor discards its result instead.
    """
    queue = TaskQueue(memory, h.run_id)
    cancelled = 0
    for task in queue.tasks(TaskStatus.QUEUED):
        ids = {str(task.payload.get(k)) for k in ("hypothesis_id", "a_id", "b_id")}
        if h.id in ids:
            queue.fail(task, reason, retryable=False)
            cancelled += 1
    return cancelled


def _apply_mark(memory: ContextMemory, hypothesis_id: str, value: ScientistMark) -> str:
    h = memory.get(Hypothesis, hypothesis_id)
    h.scientist_mark = value
    outcome = f"marked {value.value}"
    if value == ScientistMark.REJECTED and h.status not in (
        HypothesisStatus.REJECTED,
        HypothesisStatus.WITHHELD,
    ):
        h.transition(HypothesisStatus.REJECTED, "rejected by the scientist")
        outcome = "rejected by the scientist and removed from the tournament"
        cancelled = _cancel_queued_work(memory, h, "the scientist rejected this hypothesis")
        if cancelled:
            outcome += f"; {cancelled} queued task(s) dropped"
    elif value == ScientistMark.PREFERRED and h.status in (
        HypothesisStatus.REJECTED,
        HypothesisStatus.WITHHELD,
    ):
        outcome = f"marked preferred, but it is {h.status.value} and stays out of the tournament"
    h.touch()
    memory.put(h)
    return outcome


def _apply_review(memory: ContextMemory, review_id: str) -> str:
    review = memory.get(Review, review_id)
    if review.verdict != ReviewVerdict.UNSAFE:
        return "recorded"
    h = memory.get(Hypothesis, review.hypothesis_id)
    if h.status == HypothesisStatus.WITHHELD:
        return "already withheld"
    h.transition(HypothesisStatus.WITHHELD, "the scientist flagged it as unsafe")
    memory.put(h)
    outcome = "withheld: the scientist flagged it as unsafe"
    cancelled = _cancel_queued_work(memory, h, "the scientist flagged this hypothesis as unsafe")
    if cancelled:
        outcome += f"; {cancelled} queued task(s) dropped"
    return outcome
