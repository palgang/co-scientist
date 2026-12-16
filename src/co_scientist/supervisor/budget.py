"""BudgetTracker: enforces a run's compute budget (FR-004, SC-005)."""

from __future__ import annotations

import time
from collections.abc import Callable

from co_scientist.models.run import Budget, BudgetUsage

# A new task may start only if its estimated spend fits under the limit plus this slack.
OVERRUN_TOLERANCE = 0.05
DEFAULT_TASK_TOKEN_ESTIMATE = 8_000


class BudgetTracker:
    """Tracks spend against a Budget.

    Tokens and cost are reserved when a task starts (using a running per-agent average) and
    settled when it finishes, so concurrent tasks cannot jointly overshoot the limit by more
    than the tolerance as long as estimates hold.
    """

    def __init__(
        self,
        budget: Budget,
        usage: BudgetUsage | None = None,
        clock: Callable[[], float] = time.monotonic,
        cost_per_token: float = 0.0,
    ) -> None:
        self.budget = budget
        # What a token is assumed to cost until this agent has produced a priced call. Without
        # it a cost-only budget reserves nothing for the first tasks, and concurrent tasks can
        # together spend past the limit before the first sample arrives (SC-005).
        self.cost_per_token = cost_per_token
        self.usage = usage.model_copy() if usage else BudgetUsage()
        self._clock = clock
        self._segment_start: float | None = None
        self._elapsed_before = self.usage.elapsed_s
        self._reserved_tokens: dict[str, int] = {}
        self._reserved_cost: dict[str, float] = {}
        self._avg_tokens: dict[str, float] = {}
        self._avg_cost: dict[str, float] = {}
        self._counts: dict[str, int] = {}

    # time -----------------------------------------------------------------
    def start_clock(self) -> None:
        if self._segment_start is None:
            self._segment_start = self._clock()

    def stop_clock(self) -> None:
        self.usage.elapsed_s = self.elapsed()
        self._elapsed_before = self.usage.elapsed_s
        self._segment_start = None

    def elapsed(self) -> float:
        running = 0.0 if self._segment_start is None else self._clock() - self._segment_start
        return self._elapsed_before + running

    # estimates --------------------------------------------------------------
    def estimate(self, agent: str) -> tuple[int, float]:
        tokens = int(self._avg_tokens.get(agent, DEFAULT_TASK_TOKEN_ESTIMATE))
        cost = self._avg_cost.get(agent, tokens * self.cost_per_token)
        return tokens, cost

    def can_start(self, task_id: str, agent: str) -> bool:
        """Whether a task's estimated spend fits; reserves it if so."""
        if self.exhausted() is not None:
            return False
        tokens, cost = self.estimate(agent)
        reserved_tokens = sum(self._reserved_tokens.values())
        reserved_cost = sum(self._reserved_cost.values())
        b = self.budget
        if b.max_tokens is not None:
            limit = b.max_tokens * (1 + OVERRUN_TOLERANCE)
            if self.usage.tokens + reserved_tokens + tokens > limit:
                return False
        if b.max_cost_usd is not None:
            limit_cost = b.max_cost_usd * (1 + OVERRUN_TOLERANCE)
            if self.usage.cost_usd + reserved_cost + cost > limit_cost:
                return False
        self._reserved_tokens[task_id] = tokens
        self._reserved_cost[task_id] = cost
        return True

    def record(self, tokens: int, cost: float | None) -> None:
        """Add the spend of one model call."""
        self.usage.tokens += tokens
        if cost is None:
            self.usage.cost_unknown_calls += 1
        else:
            self.usage.cost_usd += cost

    def finish(self, task_id: str, agent: str, tokens: int, cost: float) -> None:
        """Release a task's reservation and update the per-agent estimate.

        A task that spent nothing says nothing about what this agent's tasks cost: its call
        failed before the model answered, or it stopped before calling at all. Folding that
        zero into the average would drive the estimate towards zero, and an estimate of zero
        reserves nothing, so every later task would pass the budget check whatever is left
        (SC-005). The reservation is released either way.
        """
        self._reserved_tokens.pop(task_id, None)
        self._reserved_cost.pop(task_id, None)
        if tokens <= 0:
            return
        n = self._counts.get(agent, 0) + 1
        self._counts[agent] = n
        prev_t = self._avg_tokens.get(agent, float(tokens))
        prev_c = self._avg_cost.get(agent, cost)
        self._avg_tokens[agent] = prev_t + (tokens - prev_t) / n if n > 1 else float(tokens)
        self._avg_cost[agent] = prev_c + (cost - prev_c) / n if n > 1 else cost

    def release(self, task_id: str) -> None:
        self._reserved_tokens.pop(task_id, None)
        self._reserved_cost.pop(task_id, None)

    # limits -----------------------------------------------------------------
    def exhausted(self, iteration: int | None = None) -> str | None:
        """Name of the first exhausted limit, or None."""
        b = self.budget
        if b.max_wall_clock_s is not None and self.elapsed() >= b.max_wall_clock_s:
            return "wall_clock"
        if b.max_tokens is not None and self.usage.tokens >= b.max_tokens:
            return "tokens"
        if b.max_cost_usd is not None and self.usage.cost_usd >= b.max_cost_usd:
            return "cost"
        if b.max_iterations is not None and iteration is not None and iteration >= b.max_iterations:
            return "iterations"
        return None

    def snapshot(self) -> BudgetUsage:
        usage = self.usage.model_copy()
        usage.elapsed_s = self.elapsed()
        return usage
