import pytest

from co_scientist.models.run import Budget, BudgetUsage
from co_scientist.supervisor.budget import OVERRUN_TOLERANCE, BudgetTracker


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
