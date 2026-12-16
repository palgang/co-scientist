import pytest

from co_scientist.models.model_config import ModelProfile, Pricing, ProviderName
from co_scientist.models.run import Budget, BudgetUsage, RunConfiguration
from co_scientist.supervisor.budget import (
    DEFAULT_TASK_TOKEN_ESTIMATE,
    OVERRUN_TOLERANCE,
    BudgetTracker,
)
from co_scientist.supervisor.supervisor import _dearest_token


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


def test_a_cost_only_budget_reserves_before_the_first_priced_call() -> None:
    """Without a price per token the cost estimate starts at zero, which reserves nothing, so
    concurrent tasks each believe the whole remaining budget is theirs (SC-005)."""
    # $0.0001 per token times the 8_000 default estimate is $0.80 reserved per task.
    tracker = BudgetTracker(Budget(max_cost_usd=2.0), cost_per_token=0.0001)
    assert tracker.estimate("generation") == (DEFAULT_TASK_TOKEN_ESTIMATE, 0.8)

    started = [f"t{i}" for i in range(10) if tracker.can_start(f"t{i}", "generation")]
    assert len(started) == 2, len(started)

    # A priced call replaces the assumption with the agent's own average.
    tracker.finish(started[0], "generation", 4_000, 0.10)
    assert tracker.estimate("generation") == (4_000, 0.10)


def test_without_pricing_the_assumption_stays_zero() -> None:
    """An unpriced profile cannot be reserved against; the token budget is the only guard."""
    tracker = BudgetTracker(Budget(max_cost_usd=2.0))
    assert tracker.estimate("generation") == (DEFAULT_TASK_TOKEN_ESTIMATE, 0.0)


def test_the_dearest_profile_sets_the_assumed_price() -> None:
    """The supervisor cannot know which profile a task will use before it runs."""
    goal = "goal_1"
    config = RunConfiguration(
        goal_id=goal,
        budget=Budget(max_cost_usd=5.0),
        default_model="cheap",
        profiles={
            "cheap": ModelProfile(
                name="cheap",
                provider=ProviderName.ANTHROPIC,
                model="claude-haiku-5-5",
                pricing=Pricing(input_per_mtok=0.1, output_per_mtok=0.5),
            ),
            "dear": ModelProfile(
                name="dear",
                provider=ProviderName.ANTHROPIC,
                model="claude-opus-5-5",
                pricing=Pricing(input_per_mtok=4.0, output_per_mtok=20.0),
            ),
            "unpriced": ModelProfile(
                name="unpriced", provider=ProviderName.OPENAI_COMPATIBLE, model="local/llama"
            ),
        },
    )
    assert _dearest_token(config) == 20.0 / 1_000_000

    config.profiles = {"unpriced": config.profiles["unpriced"]}
    assert _dearest_token(config) == 0.0
