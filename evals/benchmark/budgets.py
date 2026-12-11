"""Propose every Budget from the Benchmark's per-unit values.

    python -m evals.benchmark.budgets

Reads the unit files the build writes (``.cache/units/<name>.json``) and
prints, per Budget, the statement-weighted 70th, 80th and 90th percentile of
the pooled unit values (Alves et al., "Deriving metric thresholds from
benchmark data": the value at or below which that share of all the
Benchmark's statements lie, each unit weighted by its statements), the
Budget the 80th gives in the detector's own comparison, the current
default, and the range of the Commandment's FlaggedShare across the
Benchmark at each. Nothing is changed: the Budgets are chosen by hand.

For a Budget that flags a unit below it (``<``), "70th" means the value
that leaves 70% of statements at or above it, the 30th percentile.
"""

from __future__ import annotations

import argparse
import json
import statistics
from collections import defaultdict
from dataclasses import fields
from pathlib import Path
from typing import Callable, Iterable, Iterator

from evals.benchmark.build import CACHE_DIR
from evals.benchmark.units import BUDGETS, Budget, share_at
from moses.commandments import ALL_COMMANDMENTS, PREVIEW_COMMANDMENTS

UNITS_DIR = CACHE_DIR / "units"
LEVELS = (0.7, 0.8, 0.9)


def _histogram(pairs: Iterable[tuple[float, float]]) -> list[tuple[float, float]]:
    """(value, total weight) for each distinct value, ascending."""
    weights: dict[float, float] = defaultdict(float)
    for value, weight in pairs:
        weights[value] += weight
    return sorted(weights.items())


def weighted_percentile(pairs: Iterable[tuple[float, float]], q: float) -> float | None:
    """The smallest value at or below which ``q`` of the total weight lies;
    ``None`` when there is no weight."""
    histogram = _histogram(pairs)
    total = sum(weight for _value, weight in histogram)
    if total <= 0:
        return None
    reached = 0.0
    for value, weight in histogram:
        reached += weight
        if reached >= q * total - 1e-9 * total:
            return value
    return histogram[-1][0]


def budget_at(budget: Budget, pairs: Iterable[tuple[float, float]], level: float) -> float | None:
    """The strictest Budget, among the observed values, that leaves at least
    ``level`` of the weight unflagged in the detector's own comparison."""
    histogram = _histogram(pairs)
    total = sum(weight for _value, weight in histogram)
    if total <= 0:
        return None
    allowed = (1 - level) * total + 1e-9 * total
    if budget.flags == ">":
        return weighted_percentile(histogram, level)
    if budget.flags == ">=":
        above = total  # weight at or above the candidate
        for value, weight in histogram:
            if above <= allowed:
                return value
            above -= weight
        return histogram[-1][0] + 1
    below = total  # weight strictly below the candidate
    for value, weight in reversed(histogram):
        below -= weight
        if below <= allowed:
            return value
    return histogram[0][0]


def default_of(budget: Budget) -> float:
    (detector,) = [c for c in (*ALL_COMMANDMENTS, *PREVIEW_COMMANDMENTS) if c.number == budget.rule]
    (default,) = [f.default for f in fields(detector.RuleConfig) if f.name == budget.field]
    return default


def _spread(shares: list[float]) -> dict | None:
    if not shares:
        return None
    quartiles = statistics.quantiles(shares, n=4, method="inclusive") if len(shares) > 1 else shares * 3
    return {"min": min(shares), "median": quartiles[1], "max": max(shares)}


def propose(read: Callable[[], Iterable[dict]]) -> list[dict]:
    """One row per Budget from the ``units`` sections of unit files.
    ``read`` gives them afresh for each of two passes: percentiles from the
    pooled units, then each repository's share at the proposal, so that the
    Benchmark need not be held in memory at once."""
    histograms: dict[str, list[tuple[float, float]]] = {key: [] for key in BUDGETS}
    counts = dict.fromkeys(BUDGETS, 0)
    for units in read():
        for key in BUDGETS:
            rows = units["budgets"].get(key, ())
            counts[key] += len(rows)
            histograms[key] = _histogram([*histograms[key], *((row[2], row[3]) for row in rows)])
    cuts = {}
    for key, (budget, _extract) in BUDGETS.items():
        cuts[key] = (budget_at(budget, histograms[key], 0.8), default_of(budget))
    shares: dict[str, tuple[list[float], list[float]]] = {key: ([], []) for key in BUDGETS}
    for units in read():
        for key, (budget, _extract) in BUDGETS.items():
            for cut, found in zip(cuts[key], shares[key]):
                share = None if cut is None else share_at(budget, units, cut)
                if share is not None:
                    found.append(share)
    rows = []
    for key, (budget, _extract) in BUDGETS.items():
        levels = [level if budget.flags != "<" else 1 - level for level in LEVELS]
        proposed, default = cuts[key]
        at_proposal, at_default = shares[key]
        rows.append(
            {
                "budget": key,
                "unit": budget.unit,
                "flags": budget.flags,
                "units": counts[key],
                "percentiles": [weighted_percentile(histograms[key], q) for q in levels],
                "budget_at_80": proposed,
                "default": default,
                "share_at_80": _spread(at_proposal) if proposed is not None else None,
                "share_at_default": _spread(at_default),
            }
        )
    return rows


def unit_files(directory: Path = UNITS_DIR) -> Callable[[], Iterator[dict]]:
    """The ``units`` sections of the unit files in ``directory``, read one at
    a time each time they are asked for."""
    paths = sorted(directory.glob("*.json"))

    def read() -> Iterator[dict]:
        for path in paths:
            yield json.loads(path.read_text(encoding="utf-8"))["units"]

    return read


def _number(value) -> str:
    if value is None:
        return "-"
    return f"{value:.4g}" if isinstance(value, (int, float)) else str(value)


def _range(spread: dict | None) -> str:
    if spread is None:
        return "-"
    return f"{spread['min']:.3f} / {spread['median']:.3f} / {spread['max']:.3f}"


def render(rows: list[dict], repositories: int) -> str:
    header = (
        f"Budget proposals from {repositories} Benchmark repositories "
        "(statement-weighted percentiles of pooled unit values)\n"
        "share: the Commandment's FlaggedShare across the Benchmark, min / median / max\n\n"
        f"{'budget':<24}{'unit':<10}{'flags':<6}{'units':>9}  {'p70':>7}{'p80':>7}{'p90':>7}"
        f"  {'B@p80':>7}  {'share at B@p80':<24}{'default':>8}  {'share at default':<24}"
    )
    lines = [header]
    for row in rows:
        p70, p80, p90 = (_number(p) for p in row["percentiles"])
        lines.append(
            f"{row['budget']:<24}{row['unit']:<10}{row['flags']:<6}{row['units']:>9}  {p70:>7}{p80:>7}{p90:>7}"
            f"  {_number(row['budget_at_80']):>7}  {_range(row['share_at_80']):<24}"
            f"{_number(row['default']):>8}  {_range(row['share_at_default']):<24}"
        )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--units", type=Path, default=UNITS_DIR, help="directory of unit files")
    parser.add_argument("--json", action="store_true", help="print the rows as JSON")
    args = parser.parse_args(argv)
    read = unit_files(args.units)
    rows = propose(read)
    print(json.dumps(rows, indent=2) if args.json else render(rows, len(list(args.units.glob("*.json")))))


if __name__ == "__main__":
    main()
