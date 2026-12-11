"""The Benchmark turns pinned repositories into the quantile table that
Normalisation reads. Fetching is not tested here: it needs the network."""

from __future__ import annotations

import json
import re
import shutil
import subprocess

import pytest

from evals.benchmark.build import (
    METRICS_FILE,
    SHIPPED_TABLE,
    Repo,
    build_table,
    fetch,
    load_repos,
    measure,
    quantiles,
)
from moses import normalisation, tablets
from moses.config import Config
from moses.normalisation import Benchmark, load_benchmark, score_from_share


def test_repositories_are_pinned_to_full_commits():
    repos = load_repos()
    assert len(repos) >= 5
    assert len({r.name for r in repos}) == len(repos)
    assert all(re.fullmatch(r"[0-9a-f]{40}", r.sha) for r in repos)


def test_quantiles_interpolate_between_sorted_values():
    assert quantiles([0.4, 0.0, 0.2], count=5) == [0.0, 0.1, 0.2, 0.3, 0.4]
    assert quantiles([], count=5) == []
    assert quantiles([0.3], count=3) == [0.3, 0.3, 0.3]


def test_quantiles_need_two_ends():
    with pytest.raises(ValueError):
        quantiles([0.1, 0.2], count=1)


@pytest.mark.parametrize(
    "field, value",
    [
        ("url", "--upload-pack=touch pwned"),  # would be read by git as an option
        ("url", "git@example.com:a/b.git"),
        ("sha", "main"),
        ("sha", "-" + "a" * 39),
        ("name", "../outside"),
        ("name", "a/b"),
        ("path", "/etc"),
        ("path", "src/../../outside"),
    ],
)
def test_a_repository_entry_that_could_escape_is_refused(tmp_path, field, value):
    entry = dict(name="a", url="https://example.com/a.git", sha="a" * 40, kind="library", path="src")
    entry[field] = value
    lines = "".join(f'{key} = "{val}"\n' for key, val in entry.items())
    listing = tmp_path / "repos.toml"
    listing.write_text("[[repo]]\n" + lines, encoding="utf-8")
    with pytest.raises(ValueError):
        load_repos(listing)


def _commit(repository, message):
    def git(*args):
        done = subprocess.run(
            ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
            cwd=repository, check=True, capture_output=True, text=True,
        )
        return done.stdout.strip()

    git("add", "-A")
    git("commit", "-q", "-m", message)
    return git("rev-parse", "HEAD")


def test_only_a_clean_checkout_of_the_pinned_commit_is_judged(tmp_path):
    # A stray file in the cache would be measured as if it were the pinned commit.
    origin = tmp_path / "origin"
    origin.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=origin, check=True)
    (origin / "a.py").write_text("x = 1\n", encoding="utf-8")
    sha = _commit(origin, "one")
    repo = Repo("demo", "https://example.com/demo.git", sha, "library", ".")
    cache = tmp_path / "cache"
    shutil.copytree(origin, cache / "demo")

    assert fetch(repo, cache) == cache / "demo"  # already there: no network needed

    (cache / "demo" / "stray.py").write_text("y = 2\n", encoding="utf-8")
    with pytest.raises(RuntimeError, match="not a clean checkout"):
        fetch(repo, cache)


def test_measure_records_shares_per_tablet_and_commandment(tmp_path):
    (tmp_path / "a.py").write_text("def f(x):\n    return x\n", encoding="utf-8")
    repo = Repo("demo", "https://example.com/demo.git", "a" * 40, "library", ".")
    entry = measure(repo, tmp_path)
    assert entry["name"] == "demo" and entry["sha"] == "a" * 40
    assert entry["tablets"]["Complexity"] == 0.0
    assert entry["commandments"]["12"] == 0.0


def test_table_has_quantiles_per_tablet_and_commandment():
    metrics = [
        {"name": "b", "sha": "2" * 40, "tablets": {"Complexity": 0.6}, "commandments": {"12": 0.5}},
        {"name": "a", "sha": "1" * 40, "tablets": {"Complexity": 0.2},
         "commandments": {"12": 0.1, "11": 0.05}},
    ]
    table = build_table(metrics)
    assert table["provisional"] is True
    assert table["repositories"] == {"a": "1" * 40, "b": "2" * 40}
    assert table["tablets"]["Complexity"][0] == 0.2
    assert table["tablets"]["Complexity"][-1] == 0.6
    assert list(table["commandments"]) == ["11", "12"]


def test_a_repository_at_the_benchmark_median_scores_fifty():
    table = build_table([
        {"name": str(i), "sha": "", "tablets": {"Complexity": i / 10}, "commandments": {}}
        for i in range(11)
    ])
    assert score_from_share(0.5, table["tablets"]["Complexity"]) == pytest.approx(50.0)


def test_the_shipped_benchmark_is_the_one_the_recorded_metrics_give():
    # The table is generated: editing it by hand, or rebuilding one file and
    # not the other, would move every score without a trace.
    shipped = json.loads(SHIPPED_TABLE.read_text(encoding="utf-8"))
    assert shipped == build_table(json.loads(METRICS_FILE.read_text(encoding="utf-8")))
    assert Benchmark.from_table(shipped) == load_benchmark()
    complexity = load_benchmark().tablet("Complexity")
    assert len(complexity) == 21 and list(complexity) == sorted(complexity)
    assert complexity[0] < complexity[-1]


def _complexity(judged):
    results, _violations = judged
    (tablet,) = [t for t in results if t.name == "Complexity"]
    return tablet


def test_tablets_and_commandments_are_scored_against_the_benchmark(make_codebase, monkeypatch):
    # The same FlaggedShare is the median of this Benchmark for the Tablet and
    # its best repository for #11: one share, two scores.
    long_body = "\n".join(f"    x{i} = {i}" for i in range(60))
    codebase = make_codebase({"a.py": f"def long():\n{long_body}\n\ndef short():\n    return 1\n"})
    monkeypatch.setattr(tablets, "load_benchmark", Benchmark)
    linear = _complexity(tablets.judge_tablets(codebase, Config()))
    share = linear.flagged_share
    assert 0.5 < share < 1.0 and linear.score == pytest.approx(100 * (1 - share))

    table = {
        "tablets": {"Complexity": [share / 2, share, (1 + share) / 2]},
        "commandments": {"11": [share, (1 + share) / 2]},
    }
    monkeypatch.setattr(tablets, "load_benchmark", lambda: Benchmark.from_table(table))
    result = _complexity(tablets.judge_tablets(codebase, Config()))
    scores = {row["number"]: row["score"] for row in result.commandments}
    assert result.score == pytest.approx(50.0)
    assert scores[11] == pytest.approx(95.0, abs=0.01)
    assert scores[13] == 100.0  # no Benchmark for #13 here: linear, nothing flagged


@pytest.mark.parametrize(
    "text",
    ["not json", "[]", '{"tablets": {"Complexity": 3}, "commandments": {}}',
     '{"tablets": {"Complexity": [NaN]}, "commandments": {}}', '{"tablets": {}}'],
)
def test_an_unreadable_table_is_reported_and_judging_goes_on(tmp_path, monkeypatch, text):
    (tmp_path / "benchmark.json").write_text(text, encoding="utf-8")
    monkeypatch.setattr(normalisation.resources, "files", lambda _package: tmp_path)
    normalisation.load_benchmark.cache_clear()
    try:
        with pytest.warns(UserWarning, match="Benchmark table ignored"):
            assert normalisation.load_benchmark() == Benchmark()
    finally:
        normalisation.load_benchmark.cache_clear()


def test_a_benchmark_cannot_be_changed_by_a_caller():
    benchmark = Benchmark.from_table({"tablets": {"Complexity": [0.1, 0.2]}, "commandments": {}})
    with pytest.raises(TypeError):
        benchmark.tablets["Complexity"] = ()
    assert benchmark.tablet("Unknown") == () and benchmark.commandment(99) == ()
