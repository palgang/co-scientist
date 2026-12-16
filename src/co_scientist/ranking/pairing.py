"""Tournament pairing and convergence (contracts/agents.md, pure functions)."""

from __future__ import annotations

import random
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from co_scientist.models.tournament import MatchFormat


@dataclass(frozen=True)
class Contender:
    id: str
    rating: float
    matches_played: int
    cluster_id: str | None = None


@dataclass(frozen=True)
class Pair:
    a_id: str
    b_id: str
    format: MatchFormat


def _key(a: str, b: str) -> tuple[str, str]:
    return (a, b) if a < b else (b, a)


def top_ids(pool: Sequence[Contender], top_k: int) -> list[str]:
    ranked = sorted(pool, key=lambda c: (-c.rating, c.id))
    return [c.id for c in ranked[:top_k]]


def select_pairs(
    pool: Sequence[Contender],
    n: int,
    top_k: int,
    duplicates: Iterable[tuple[str, str]] = (),
    played: Iterable[tuple[str, str]] = (),
    busy: Iterable[str] = (),
    rng: random.Random | None = None,
    pinned: Iterable[str] = (),
) -> list[Pair]:
    """Choose up to n pairs.

    Prefers hypotheses with few matches, opponents in the same cluster, and pairs not played yet.
    Never pairs a hypothesis with itself or with a flagged duplicate, and never uses a hypothesis
    in more than one pair per call (or one already busy in a running match). Pairs where both
    sides are in the current top_k use the debate format. `pinned` hypotheses (the scientist's
    preferred ones) count as top_k whatever their rating, so they are always debated.
    """
    rng = rng or random.Random(0)
    dup = {_key(a, b) for a, b in duplicates}
    played_counts: dict[tuple[str, str], int] = {}
    for x, y in played:
        k = _key(x, y)
        played_counts[k] = played_counts.get(k, 0) + 1
    used = set(busy)
    pins = set(pinned)
    top = set(top_ids(pool, top_k)) | (pins & {c.id for c in pool})
    candidates = [c for c in pool if c.id not in used]
    # Pinned contenders are picked first, so a preferred hypothesis gets a slot whenever one
    # is free, not only the debate format once chosen.
    order = sorted(candidates, key=lambda c: (c.id not in pins, c.matches_played, rng.random()))
    pairs: list[Pair] = []
    for a in order:
        if len(pairs) >= n:
            break
        if a.id in used:
            continue
        options = [
            c
            for c in candidates
            if c.id != a.id and c.id not in used and _key(a.id, c.id) not in dup
        ]
        if not options:
            continue

        def score(b: Contender, a: Contender = a) -> tuple[int, int, int, float, float]:
            same_cluster = 0 if a.cluster_id is not None and a.cluster_id == b.cluster_id else 1
            return (
                played_counts.get(_key(a.id, b.id), 0),
                same_cluster,
                b.matches_played,
                abs(a.rating - b.rating),
                rng.random(),
            )

        second = min(options, key=score)
        both_top = a.id in top and second.id in top
        fmt = MatchFormat.DEBATE if both_top else MatchFormat.SINGLE_TURN
        pairs.append(Pair(a.id, second.id, fmt))
        used.update((a.id, second.id))
    return pairs


def converged(history: Sequence[Sequence[str]], window: int) -> bool:
    """True when the top-k set was identical for the last `window` recorded matches."""
    if window <= 0 or len(history) < window:
        return False
    recent = [frozenset(h) for h in history[-window:]]
    return all(r == recent[0] for r in recent) and len(recent[0]) > 0
