"""Normalisation places a FlaggedShare among the Benchmark repositories. Its
shape is what lets a Loop or a ratchet see progress anywhere on the scale."""

from __future__ import annotations

import pytest

from moses.normalisation import score_from_share

# 21 quantiles with ties at both ends, as a real Benchmark produces.
QUANTILES = [0.0, 0.0, 0.0, 0.02, 0.04, 0.05, 0.07, 0.08, 0.10, 0.12, 0.15,
             0.18, 0.20, 0.24, 0.28, 0.33, 0.40, 0.48, 0.55, 0.55, 0.70]


def test_nothing_flagged_is_perfect_and_everything_flagged_is_zero():
    assert score_from_share(0.0, QUANTILES) == 100.0
    assert score_from_share(1.0, QUANTILES) == 0.0


def test_the_median_benchmark_repository_scores_fifty():
    assert score_from_share(QUANTILES[10], QUANTILES) == pytest.approx(50.0)


def test_best_and_worst_benchmark_repositories_leave_headroom():
    quantiles = [0.1, 0.2, 0.3, 0.4, 0.5]
    assert score_from_share(0.1, quantiles) == pytest.approx(95.0)
    assert score_from_share(0.5, quantiles) == pytest.approx(5.0)
    assert 95.0 < score_from_share(0.05, quantiles) < 100.0
    assert 0.0 < score_from_share(0.75, quantiles) < 5.0


def test_score_never_rises_as_more_code_is_flagged():
    grid = [i / 2000 for i in range(2001)]
    scores = [score_from_share(x, QUANTILES) for x in grid]
    assert all(a >= b for a, b in zip(scores, scores[1:]))


def test_no_cliff_at_a_tied_quantile():
    for tied in (0.0, 0.55):
        assert score_from_share(tied + 1e-9, QUANTILES) == pytest.approx(
            score_from_share(tied, QUANTILES), abs=1e-3
        )


def test_without_a_benchmark_the_mapping_is_linear():
    assert score_from_share(0.25) == 75.0


def test_out_of_range_shares_are_clamped():
    assert score_from_share(-0.1, QUANTILES) == 100.0
    assert score_from_share(1.7, QUANTILES) == 0.0
