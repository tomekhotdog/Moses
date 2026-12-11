"""Normalisation: a FlaggedShare's position among the Benchmark repositories.

One mechanism for every Tablet and Commandment. The best Benchmark repository
maps to 95 and the worst to 5, leaving headroom at both ends; nothing flagged is
100 and everything flagged is 0; the mapping is piecewise linear in between.
"""

from __future__ import annotations

import json
import math
from bisect import bisect_right
from collections import defaultdict
from functools import lru_cache
from importlib import resources
from typing import Sequence

BEST = 95.0
WORST = 5.0


def _knots(quantiles: Sequence[float]) -> list[tuple[float, float]]:
    """(share, score) knots, share ascending. Repositories tied on a share take
    the middle of their ranks, so a Benchmark that is all one value places that
    value at its median. The two anchors always win: a Benchmark value of 0 or
    1 still scores 100 or 0."""
    if any(math.isnan(q) for q in quantiles):
        raise ValueError("Benchmark quantile is NaN")
    ordered = sorted(min(1.0, max(0.0, float(q))) for q in quantiles)
    last = len(ordered) - 1
    ranks: dict[float, list[int]] = defaultdict(list)
    for rank, share in enumerate(ordered):
        ranks[share].append(rank)
    points = {}
    for share, tied in ranks.items():
        position = sum(tied) / len(tied) / last if last else 0.5
        points[share] = BEST - (BEST - WORST) * position
    points[0.0] = 100.0
    points[1.0] = 0.0
    return sorted(points.items())


def score_from_share(share: float, quantiles: Sequence[float] = ()) -> float:
    """Map a FlaggedShare in [0, 1] to a score in [0, 100].

    ``quantiles`` are evenly spaced Benchmark quantiles of the same metric.
    Without them the mapping is linear — the provisional scale used before a
    Benchmark exists for the metric.
    """
    if math.isnan(share):
        raise ValueError("FlaggedShare is NaN: an empty population is not measured, not scored")
    share = min(1.0, max(0.0, share))
    if not quantiles:
        return 100.0 * (1.0 - share)
    knots = _knots(quantiles)
    upper = bisect_right([x for x, _ in knots], share)
    if upper == len(knots):
        return 0.0
    (x0, y0), (x1, y1) = knots[upper - 1], knots[upper]
    return y0 + (y1 - y0) * (share - x0) / (x1 - x0)


@lru_cache(maxsize=1)
def load_benchmark() -> dict:
    """The shipped Benchmark quantile table. Empty before one has been built,
    in which case every score falls back to the linear mapping."""
    table = resources.files("moses.data") / "benchmark.json"
    if not table.is_file():
        return {"tablets": {}, "commandments": {}}
    return json.loads(table.read_text(encoding="utf-8"))
