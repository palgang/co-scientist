import pytest

from co_scientist.ranking.elo import expected, update


def test_expected_is_symmetric() -> None:
    assert expected(1200, 1200) == pytest.approx(0.5)
    assert expected(1400, 1200) + expected(1200, 1400) == pytest.approx(1.0)
    assert expected(1400, 1200) > 0.5


def test_update_conserves_total_rating() -> None:
    a, b = update(1200, 1300, "a", 32)
    assert a + b == pytest.approx(2500)
    assert a > 1200 and b < 1300


def test_upset_moves_more_than_expected_win() -> None:
    upset_gain = update(1200, 1400, "a", 32)[0] - 1200
    expected_gain = update(1400, 1200, "a", 32)[0] - 1400
    assert upset_gain > expected_gain > 0


def test_void_match_leaves_ratings_unchanged() -> None:
    assert update(1234.5, 1100.0, None, 32) == (1234.5, 1100.0)


def test_b_wins() -> None:
    a, b = update(1200, 1200, "b", 32)
    assert a == pytest.approx(1184) and b == pytest.approx(1216)
