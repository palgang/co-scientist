import random

from co_scientist.models.tournament import MatchFormat
from co_scientist.ranking.pairing import Contender, converged, select_pairs, top_ids


def pool(n: int, clusters: dict[str, str] | None = None) -> list[Contender]:
    clusters = clusters or {}
    return [Contender(f"h{i}", 1200 + i * 10, 0, clusters.get(f"h{i}")) for i in range(n)]


def test_never_pairs_self_or_reuses_a_hypothesis() -> None:
    pairs = select_pairs(pool(6), n=10, top_k=2, rng=random.Random(1))
    ids = [x for p in pairs for x in (p.a_id, p.b_id)]
    assert len(ids) == len(set(ids)) == 6
    assert all(p.a_id != p.b_id for p in pairs)


def test_respects_n_busy_and_duplicates() -> None:
    pairs = select_pairs(
        pool(4), n=5, top_k=0, busy=["h0"], duplicates=[("h1", "h2"), ("h1", "h3")]
    )
    flat = {x for p in pairs for x in (p.a_id, p.b_id)}
    assert "h0" not in flat
    assert all({p.a_id, p.b_id} not in ({"h1", "h2"}, {"h1", "h3"}) for p in pairs)
    assert len(select_pairs(pool(10), n=2, top_k=0)) == 2


def test_prefers_same_cluster_and_unplayed_pairs() -> None:
    clusters = {"h0": "x", "h1": "y", "h2": "x", "h3": "y"}
    pairs = select_pairs(pool(4, clusters), n=2, top_k=0, rng=random.Random(0))
    for p in pairs:
        assert clusters[p.a_id] == clusters[p.b_id]
    played = [("h0", "h2")] * 3
    pairs = select_pairs(pool(3), n=1, top_k=0, played=played, rng=random.Random(0))
    assert {pairs[0].a_id, pairs[0].b_id} != {"h0", "h2"}


def test_prefers_underplayed_hypotheses() -> None:
    contenders = [Contender("a", 1200, 9), Contender("b", 1200, 9), Contender("c", 1200, 0)]
    pairs = select_pairs(contenders, n=1, top_k=0)
    assert "c" in (pairs[0].a_id, pairs[0].b_id)


def test_debate_only_between_top_k() -> None:
    contenders = pool(6)
    top = set(top_ids(contenders, 2))
    assert top == {"h5", "h4"}
    pairs = select_pairs(contenders, n=3, top_k=6)
    assert all(p.format == MatchFormat.DEBATE for p in pairs)
    pairs = select_pairs(contenders, n=3, top_k=0)
    assert all(p.format == MatchFormat.SINGLE_TURN for p in pairs)


def test_converged() -> None:
    assert not converged([], 3)
    assert not converged([["a", "b"], ["b", "a"]], 3)
    assert converged([["x"], ["a", "b"], ["b", "a"], ["a", "b"]], 3)
    assert not converged([["a", "b"], ["a", "c"], ["a", "b"]], 3)


def test_pinned_contenders_get_a_slot_before_others() -> None:
    """`--preferred` must reserve a pairing slot, not only pick the debate format."""
    # The pinned contender has the most matches, so without pinning it would sort last.
    pool = [
        Contender("a", 1200.0, 9),
        Contender("b", 1200.0, 0),
        Contender("c", 1200.0, 0),
        Contender("d", 1200.0, 0),
    ]
    pairs = select_pairs(pool, n=1, top_k=2, pinned=["a"], rng=random.Random(1))
    assert len(pairs) == 1
    assert "a" in (pairs[0].a_id, pairs[0].b_id), "the pinned contender takes the only slot"


def test_a_pinned_contender_counts_as_top_k_for_the_debate_format() -> None:
    """Pinning makes a low-rated hypothesis debate the leaders rather than play a single turn."""
    pool = [Contender("leader", 1400.0, 0), Contender("weak", 900.0, 0)]
    unpinned = select_pairs(pool, n=1, top_k=1, rng=random.Random(1))
    assert unpinned[0].format == MatchFormat.SINGLE_TURN

    pinned = select_pairs(pool, n=1, top_k=1, pinned=["weak"], rng=random.Random(1))
    assert pinned[0].format == MatchFormat.DEBATE


def test_pinned_contender_is_still_skipped_when_busy() -> None:
    pool = [Contender("a", 1200.0, 0), Contender("b", 1200.0, 0), Contender("c", 1200.0, 0)]
    pairs = select_pairs(pool, n=1, top_k=2, pinned=["a"], busy=["a"], rng=random.Random(1))
    assert pairs and "a" not in (pairs[0].a_id, pairs[0].b_id)
