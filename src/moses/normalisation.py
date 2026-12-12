"""Normalisation: a FlaggedShare's position among the Benchmark repositories.

One mechanism for every Tablet and Commandment. The best Benchmark repository
maps to 95 and the worst to 5, leaving headroom at both ends; nothing flagged is
100 and everything flagged is 0; the mapping is piecewise linear in between.
"""

from __future__ import annotations

import hashlib
import json
import math
import warnings
from bisect import bisect_right
from collections import defaultdict
from dataclasses import dataclass
from functools import lru_cache
from importlib import resources
from types import MappingProxyType
from typing import Mapping, Sequence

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


@dataclass(frozen=True)
class Benchmark:
    """Quantiles of the Benchmark repositories' FlaggedShares, per Tablet and
    per Commandment. An empty Benchmark puts every score on the linear scale.
    ``signature`` is the digest of the detectors that judged it (empty when
    the table records none); ``repositories`` counts what it judged."""

    tablets: Mapping[str, tuple[float, ...]] = MappingProxyType({})
    commandments: Mapping[str, tuple[float, ...]] = MappingProxyType({})
    signature: str = ""
    repositories: int = 0

    def tablet(self, name: str) -> tuple[float, ...]:
        return self.tablets.get(name, ())

    def commandment(self, number: int) -> tuple[float, ...]:
        return self.commandments.get(str(number), ())

    @classmethod
    def from_table(cls, table: dict) -> Benchmark:
        """Read a table written by ``evals.benchmark.build``. Raises
        ``ValueError`` or ``TypeError`` when it is not one."""
        signed = table.get("signature")
        return cls(
            _section(table, "tablets"),
            _section(table, "commandments"),
            signature=signature_digest(signed) if signed else "",
            repositories=len(table.get("repositories", ())),
        )

    def describe(self) -> dict:
        """What a Verdict records of the Benchmark it was scored against."""
        return {"repositories": self.repositories, "signature": self.signature}


def signature_digest(signature: dict) -> str:
    """The digest of a detector signature (``evals.benchmark.build``)."""
    return hashlib.sha256(json.dumps(signature, sort_keys=True).encode("utf-8")).hexdigest()


def _section(table: dict, name: str) -> Mapping[str, tuple[float, ...]]:
    section = {str(key): tuple(map(float, values)) for key, values in table[name].items()}
    for key, values in section.items():
        if not all(0.0 <= value <= 1.0 for value in values):
            raise ValueError(f"{name}[{key}] holds a quantile outside 0..1")
    return MappingProxyType(section)


@lru_cache(maxsize=1)
def load_benchmark() -> Benchmark:
    """The shipped Benchmark. Empty before one has been built; a table that
    cannot be read is reported and ignored, so judging never fails on it."""
    source = resources.files("moses.data") / "benchmark.json"
    if not source.is_file():
        return Benchmark()
    try:
        return Benchmark.from_table(json.loads(source.read_text(encoding="utf-8")))
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as error:
        warnings.warn(
            f"Benchmark table ignored, scores use the linear scale: {error!r}", stacklevel=2
        )
        return Benchmark()
