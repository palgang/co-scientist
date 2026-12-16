import pytest

from co_scientist.models.run import Budget, BudgetUsage
from co_scientist.supervisor.budget import (
    DEFAULT_TASK_TOKEN_ESTIMATE,
    OVERRUN_TOLERANCE,
    BudgetTracker,
)


class Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


def test_budget_requires_a_limit() -> None:
    with pytest.raises(ValueError):
        Budget()


def test_tokens_and_cost_exhaust() -> None:
    t = BudgetTracker(Budget(max_tokens=1000, max_cost_usd=1.0))
    assert t.exhausted() is None
    t.record(1000, 0.5)
    assert t.exhausted() == "tokens"
    t = BudgetTracker(Budget(max_cost_usd=1.0))
    t.record(10, 1.0)
    assert t.exhausted() == "cost"


def test_unknown_cost_is_counted_not_priced() -> None:
    t = BudgetTracker(Budget(max_cost_usd=1.0))
    t.record(500, None)
    assert t.usage.cost_unknown_calls == 1
    assert t.usage.cost_usd == 0 and t.usage.tokens == 500


def test_wall_clock_and_resume() -> None:
    clock = Clock()
    t = BudgetTracker(Budget(max_wall_clock_s=10), clock=clock)
    t.start_clock()
    clock.now = 6
    t.stop_clock()
    assert t.usage.elapsed_s == 6
    resumed = BudgetTracker(Budget(max_wall_clock_s=10), BudgetUsage(elapsed_s=6), clock=clock)
    resumed.start_clock()
    clock.now = 10
    assert resumed.exhausted() == "wall_clock"


def test_iterations() -> None:
    t = BudgetTracker(Budget(max_iterations=2))
    assert t.exhausted(iteration=1) is None
    assert t.exhausted(iteration=2) == "iterations"


def test_reservations_bound_overrun() -> None:
    """Concurrent starts cannot jointly exceed the limit plus tolerance (SC-005)."""
    limit = 100_000
    t = BudgetTracker(Budget(max_tokens=limit))
    t.finish("warm", "generation", 10_000, 0.0)  # running average: 10k tokens per task
    started = []
    for i in range(50):
        if t.can_start(f"t{i}", "generation"):
            started.append(f"t{i}")
    assert len(started) * 10_000 <= limit * (1 + OVERRUN_TOLERANCE)
    for task_id in started:
        t.record(10_000, 0.0)
        t.finish(task_id, "generation", 10_000, 0.0)
    assert t.usage.tokens <= limit * (1 + OVERRUN_TOLERANCE)
    assert not t.can_start("late", "generation")


def test_a_task_that_spent_nothing_does_not_zero_the_estimate() -> None:
    """A failed call must not drive the per-agent estimate to zero (SC-005).

    An estimate of zero reserves nothing, so every later task would pass the budget check
    however little budget is left.
    """
    tracker = BudgetTracker(Budget(max_tokens=20_000))
    assert tracker.can_start("t1", "generation")
    tracker.finish("t1", "generation", 0, 0.0)  # the provider call failed
    tokens, cost = tracker.estimate("generation")
    assert tokens == DEFAULT_TASK_TOKEN_ESTIMATE
    assert cost == 0.0

    # A real sample still teaches the estimate.
    assert tracker.can_start("t2", "generation")
    tracker.finish("t2", "generation", 5_000, 0.25)
    assert tracker.estimate("generation") == (5_000, 0.25)


def test_concurrent_tasks_still_reserve_after_a_failure() -> None:
    """Reservations are what keep concurrent tasks from jointly overshooting.

    A zeroed estimate reserves nothing, so every task in flight would believe the whole
    remaining budget is available to it.
    """
    tracker = BudgetTracker(Budget(max_tokens=20_000))
    assert tracker.can_start("t0", "generation")
    tracker.finish("t0", "generation", 0, 0.0)  # the first call for this agent fails

    started = [f"t{i}" for i in range(1, 10) if tracker.can_start(f"t{i}", "generation")]
    # 20_000 plus tolerance divided by the 8_000 default estimate.
    assert len(started) == 2, len(started)
