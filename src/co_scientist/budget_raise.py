"""Raising the cost limit of a run that stopped on it (specs/010).

The team API and the CLI both ask here whether a run can be given a new cost limit when it is
resumed, whether it needs one, and whether an amount is valid, so they give the same answers.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from co_scientist.models.run import Run, RunStatus, StopReason


class CostLimitError(ValueError):
    """A resume that is refused because of its cost limit, or for want of one."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class CostRaiseOffer:
    """A run that can be resumed with a new cost limit."""

    used_usd: float
    limit_usd: float
    required: bool


def _not_raisable(run: Run, own_limit: float | None) -> str | None:
    """Why a new cost limit is not what this run needs, or None if it is."""
    if run.status != RunStatus.STOPPED or run.stop_reason != StopReason.BUDGET:
        return "the run did not stop on its own cost limit"
    if own_limit is None:
        return "the run has no cost limit"
    budget = run.config.budget
    if budget.max_cost_usd is not None and budget.max_cost_usd < own_limit:
        # The worker lowers the limit it runs with to what the team has left this month.
        return "the run stopped at the team's monthly cap, below its own cost limit"
    if budget.max_wall_clock_s is not None and run.usage.elapsed_s >= budget.max_wall_clock_s:
        return "the run's time limit is used up, so more money would not let it continue"
    if budget.max_tokens is not None and run.usage.tokens >= budget.max_tokens:
        return "the run's token limit is used up, so more money would not let it continue"
    return None


def offer(run: Run, own_limit: float | None) -> CostRaiseOffer | None:
    """The new limit this run can be given, or None. `own_limit` is the limit set for the run,
    which the one in its configuration can be lower than in a team deployment."""
    if own_limit is None or _not_raisable(run, own_limit):
        return None
    used = run.usage.cost_usd
    # A run usually stops a little below its limit, when the next task does not fit. If it has a
    # token limit too, that may be the one that was short.
    required = used >= own_limit or run.config.budget.max_tokens is None
    return CostRaiseOffer(used_usd=used, limit_usd=own_limit, required=required)


def check(run: Run, own_limit: float | None, new_limit: float | None) -> None:
    """Raise CostLimitError unless the run may be resumed with this new limit (None: with none)."""
    offered = offer(run, own_limit)
    if new_limit is None:
        if offered is not None and offered.required:
            raise CostLimitError(
                "cost_limit_required",
                f"the run has used {_used(offered.used_usd)} of {offered.limit_usd:.2f} USD; "
                "give a higher cost limit to continue it",
            )
        return
    if offered is None:
        raise CostLimitError(
            "cost_limit_not_raisable",
            f"{_not_raisable(run, own_limit)}; a new cost limit cannot be given",
        )
    if not math.isfinite(new_limit):
        raise CostLimitError("invalid_cost_limit", "the new cost limit must be a number")
    if new_limit <= 0:
        raise CostLimitError("invalid_cost_limit", "the new cost limit must be above 0")
    if new_limit <= offered.limit_usd:
        raise CostLimitError(
            "invalid_cost_limit",
            f"the new cost limit must be above the current limit of {offered.limit_usd:.2f} USD; "
            "it is the new total, not an amount to add",
        )
    if new_limit <= offered.used_usd:
        raise CostLimitError(
            "invalid_cost_limit",
            f"the new cost limit must be above the {_used(offered.used_usd)} USD already used",
        )


def _used(amount: float) -> str:
    """Rounded up to a cent, so that a refusal never names an amount below what was spent."""
    return f"{math.ceil(round(amount * 100, 6)) / 100:.2f}"
