"""Hermetic tests for the pure helpers of run.mos_utmos (no model, no audio)."""

import math

import pytest

from run.mos_utmos import best_label, rank_correlation, summarize


def test_rank_correlation_perfect_positive():
    assert rank_correlation([1, 2, 3, 4], [10, 20, 30, 40]) == pytest.approx(1.0)


def test_rank_correlation_perfect_negative():
    assert rank_correlation([1, 2, 3, 4], [40, 30, 20, 10]) == pytest.approx(-1.0)


def test_rank_correlation_is_rank_based_not_linear():
    # Same order as [1, 2, 3, 4] but a strongly non-linear scale.
    assert rank_correlation([1, 2, 3, 4], [1, 100, 101, 10_000]) == pytest.approx(1.0)


def test_rank_correlation_handles_ties():
    assert rank_correlation([1, 2, 2, 3], [1, 2, 3, 4]) == pytest.approx(
        4.5 / math.sqrt(4.5 * 5.0))


def test_rank_correlation_ignores_none_pairs():
    assert rank_correlation([1, None, 3], [1, 99, 3]) == pytest.approx(1.0)
    assert rank_correlation([None, None], [1, 2]) is None


def test_rank_correlation_requires_two_pairs():
    assert rank_correlation([1], [1]) is None
    assert rank_correlation([], []) is None


def test_rank_correlation_constant_side_is_undefined():
    assert rank_correlation([2, 2, 2], [1, 2, 3]) is None


def test_summarize_ignores_none_and_uses_population_std():
    summary = summarize({"hu": [1.0, 2.0, None, 3.0], "empty": [None]})
    assert summary["hu"]["count"] == 3
    assert summary["hu"]["mean"] == pytest.approx(2.0)
    assert summary["hu"]["std"] == pytest.approx(math.sqrt(2.0 / 3.0))
    assert summary["empty"] == {"count": 0, "mean": None, "std": None}


def test_best_label_picks_max_and_keeps_first_on_tie():
    assert best_label({"A": 1.0, "B": 2.0, "C": None}) == "B"
    assert best_label({"A": 2.0, "B": 2.0, "C": 1.0}) == "A"


def test_best_label_all_none_is_empty():
    assert best_label({"A": None, "B": None, "C": None}) == ""
