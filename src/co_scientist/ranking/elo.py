"""Pure Elo rating math (research.md R7)."""

from __future__ import annotations

from typing import Literal

Winner = Literal["a", "b"] | None


def expected(r_a: float, r_b: float) -> float:
    """Probability that A beats B."""
    return 1.0 / (1.0 + 10 ** ((r_b - r_a) / 400.0))


def update(r_a: float, r_b: float, winner: Winner, k: float) -> tuple[float, float]:
    """Return new ratings. A void match (winner None) leaves ratings unchanged."""
    if winner is None:
        return r_a, r_b
    e_a = expected(r_a, r_b)
    s_a = 1.0 if winner == "a" else 0.0
    delta = k * (s_a - e_a)
    return r_a + delta, r_b - delta
