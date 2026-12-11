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


@pytest.mark.parametrize("quantiles", [QUANTILES, [0.0] * 5, [1.0] * 5, [0.4] * 5, ()])
def test_score_never_rises_as_more_code_is_flagged(quantiles):
    grid = [i / 2000 for i in range(2001)]
    scores = [score_from_share(x, quantiles) for x in grid]
    assert all(a >= b for a, b in zip(scores, scores[1:]))
    assert all(0.0 <= s <= 100.0 for s in scores)


def test_tied_repositories_share_the_middle_of_their_ranks():
    # 0.55 holds ranks 18 and 19 of 0..20: position 18.5 / 20.
    assert score_from_share(0.55, QUANTILES) == pytest.approx(95.0 - 90.0 * 18.5 / 20)


def test_a_benchmark_of_one_value_places_that_value_at_the_median():
    # However many repositories agree, agreeing with them is being typical.
    assert score_from_share(0.3, [0.3]) == pytest.approx(50.0)
    assert score_from_share(0.3, [0.3] * 5) == pytest.approx(50.0)


def test_quantile_order_does_not_matter():
    shuffled = [0.5, 0.1, 0.3, 0.2, 0.4]
    for share in (0.05, 0.1, 0.25, 0.5, 0.8):
        assert score_from_share(share, shuffled) == score_from_share(share, sorted(shuffled))


def test_a_benchmark_repository_with_everything_flagged_still_scores_zero():
    assert score_from_share(1.0, [0.2, 0.6, 1.0]) == 0.0
    assert score_from_share(0.6, [0.2, 0.6, 1.0]) == pytest.approx(50.0)


def test_without_a_benchmark_the_mapping_is_linear():
    assert score_from_share(0.25) == 75.0


def test_out_of_range_shares_are_clamped():
    assert score_from_share(-0.1, QUANTILES) == 100.0
    assert score_from_share(1.7, QUANTILES) == 0.0
    assert score_from_share(-0.1) == 100.0
    assert score_from_share(1.7) == 0.0


def test_an_undefined_share_is_an_error_not_a_perfect_score():
    with pytest.raises(ValueError, match="NaN"):
        score_from_share(float("nan"), QUANTILES)


def test_an_undefined_benchmark_value_is_an_error_not_a_best_repository():
    with pytest.raises(ValueError, match="NaN"):
        score_from_share(0.3, [0.1, float("nan"), 0.5])


def test_benchmark_values_outside_the_unit_interval_are_clamped():
    assert score_from_share(0.5, [-0.2, 0.3, 1.4]) == score_from_share(0.5, [0.0, 0.3, 1.0])
