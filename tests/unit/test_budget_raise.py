"""The rule for raising a stopped run's cost limit (specs/010 FR-003 to FR-005)."""

from __future__ import annotations

from typing import Any

import pytest
from pydantic import ValidationError

from co_scientist.budget_raise import CostLimitError, CostRaiseOffer, check, offer
from co_scientist.models.run import (
    Budget,
    BudgetRaise,
    BudgetUsage,
    Run,
    RunConfiguration,
    RunStatus,
    StopReason,
)


def stopped(
    used: float = 5.1,
    limit: float | None = 5.0,
    status: RunStatus = RunStatus.STOPPED,
    reason: StopReason | None = StopReason.BUDGET,
    tokens: int = 1000,
    elapsed: float = 60.0,
    **budget: Any,
) -> Run:
    return Run(
        goal_id="goal_1",
        config=RunConfiguration(
            goal_id="goal_1",
            default_model="opus",
            budget=Budget(max_cost_usd=limit, max_iterations=3, **budget),
        ),
        status=status,
        stop_reason=reason,
        usage=BudgetUsage(tokens=tokens, cost_usd=used, elapsed_s=elapsed),
    )


def refusal(run: Run, own: float | None, new: float | None) -> CostLimitError:
    with pytest.raises(CostLimitError) as caught:
        check(run, own, new)
    return caught.value


def test_a_run_stopped_on_its_cost_limit_needs_a_higher_one() -> None:
    run = stopped()
    assert offer(run, 5.0) == CostRaiseOffer(used_usd=5.1, limit_usd=5.0, required=True)
    check(run, 5.0, 10.0)
    error = refusal(run, 5.0, None)
    assert error.code == "cost_limit_required"
    assert "5.10 of 5.00 USD" in str(error)


def test_stopping_just_short_of_the_limit_counts_too() -> None:
    assert offer(stopped(used=4.8), 5.0) == CostRaiseOffer(4.8, 5.0, required=True)


@pytest.mark.parametrize(
    ("new", "says"),
    [
        (0.0, "above 0"),
        (-1.0, "above 0"),
        (float("nan"), "a number"),
        (float("inf"), "a number"),
        (4.0, "current limit of 5.00 USD"),
        (5.0, "current limit of 5.00 USD"),
        (5.1, "5.10 USD already used"),
    ],
)
def test_invalid_amounts_are_refused_with_the_reason(new: float, says: str) -> None:
    error = refusal(stopped(), 5.0, new)
    assert error.code == "invalid_cost_limit"
    assert says in str(error)


def test_the_amount_used_is_never_understated() -> None:
    assert "5.01 USD already used" in str(refusal(stopped(used=5.004), 5.0, 5.003))


def test_with_a_token_limit_a_new_cost_limit_is_offered_but_not_required() -> None:
    run = stopped(used=4.8, max_tokens=2000)
    assert offer(run, 5.0) == CostRaiseOffer(4.8, 5.0, required=False)
    check(run, 5.0, None)
    check(run, 5.0, 10.0)
    used_up = offer(stopped(used=5.0, max_tokens=2000), 5.0)
    assert used_up is not None and used_up.required


@pytest.mark.parametrize(
    ("run", "own", "says"),
    [
        (stopped(status=RunStatus.PAUSED, reason=None), 5.0, "did not stop on its own cost limit"),
        (stopped(status=RunStatus.DRAFT, reason=None), 5.0, "did not stop on its own cost limit"),
        (stopped(reason=StopReason.ERROR), 5.0, "did not stop on its own cost limit"),
        (stopped(reason=None), 5.0, "did not stop on its own cost limit"),
        (stopped(limit=None), None, "has no cost limit"),
        (stopped(limit=2.0, used=2.0), 5.0, "team's monthly cap"),
        (stopped(max_wall_clock_s=60.0), 5.0, "time limit"),
        (stopped(max_tokens=1000), 5.0, "token limit"),
    ],
)
def test_other_runs_resume_without_a_limit_and_refuse_one(
    run: Run, own: float | None, says: str
) -> None:
    assert offer(run, own) is None
    check(run, own, None)
    error = refusal(run, own, 10.0)
    assert error.code == "cost_limit_not_raisable"
    assert says in str(error)


def test_the_record_only_describes_an_increase() -> None:
    kept = BudgetRaise(run_id="run_1", previous_usd=5.0, new_usd=10.0, by="ann@lab.eu")
    assert BudgetRaise.model_validate_json(kept.model_dump_json()) == kept
    assert kept.id.startswith("brs_") and kept.run_key == "run_1"
    for previous, new in ((5.0, 5.0), (5.0, 4.0), (0.0, 1.0), (5.0, float("inf"))):
        with pytest.raises(ValidationError):
            BudgetRaise(run_id="run_1", previous_usd=previous, new_usd=new, by="ann@lab.eu")
