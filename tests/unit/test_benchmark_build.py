"""The Benchmark turns pinned repositories into the quantile table that
Normalisation reads. Fetching is not tested here: it needs the network."""

from __future__ import annotations

import re

import pytest

from evals.benchmark.build import build_table, load_repos, quantiles
from moses.normalisation import load_benchmark, score_from_share


def test_repositories_are_pinned_to_full_commits():
    repos = load_repos()
    assert len(repos) >= 5
    assert len({r.name for r in repos}) == len(repos)
    assert all(re.fullmatch(r"[0-9a-f]{40}", r.sha) for r in repos)


def test_quantiles_interpolate_between_sorted_values():
    assert quantiles([0.4, 0.0, 0.2], count=5) == [0.0, 0.1, 0.2, 0.3, 0.4]
    assert quantiles([], count=5) == []
    assert quantiles([0.3], count=3) == [0.3, 0.3, 0.3]


def test_table_has_quantiles_per_tablet_and_commandment():
    metrics = [
        {"name": "a", "tablets": {"Complexity": 0.2}, "commandments": {"12": 0.1, "11": 0.05}},
        {"name": "b", "tablets": {"Complexity": 0.6}, "commandments": {"12": 0.5}},
    ]
    table = build_table(metrics)
    assert table["provisional"] is True
    assert table["repositories"] == ["a", "b"]
    assert table["tablets"]["Complexity"][0] == 0.2
    assert table["tablets"]["Complexity"][-1] == 0.6
    assert list(table["commandments"]) == ["11", "12"]


def test_a_repository_at_the_benchmark_median_scores_fifty():
    table = build_table([
        {"name": str(i), "tablets": {"Complexity": i / 10}, "commandments": {}} for i in range(11)
    ])
    assert score_from_share(0.5, table["tablets"]["Complexity"]) == pytest.approx(50.0)


def test_shipped_benchmark_covers_the_complexity_tablet():
    table = load_benchmark()
    assert len(table["tablets"]["Complexity"]) == 21
