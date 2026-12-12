"""The Benchmark turns pinned repositories into the quantile table that
Normalisation reads. Fetching is not tested here: it needs the network."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tomllib

import pytest

from evals.benchmark import build as build_module
from evals.benchmark.build import (
    METRICS_FILE,
    REPOS_FILE,
    SHIPPED_TABLE,
    STAR_TIERS,
    Repo,
    build,
    build_table,
    detector_signature,
    fetch,
    load_repos,
    measure,
    quantiles,
    signature_digest,
)
from moses import normalisation, tablets
from moses.config import Config
from moses.normalisation import Benchmark, load_benchmark, score_from_share


def test_repositories_are_pinned_to_full_commits():
    repos = load_repos()
    assert len({r.name for r in repos}) == len(repos)
    assert all(re.fullmatch(r"[0-9a-f]{40}", r.sha) for r in repos)


def test_the_benchmark_is_large_enough_to_rank_and_weighted_to_services():
    # Normalisation places a repository among the Benchmark's: with a handful
    # the quantiles are a few points, and a Benchmark of frameworks would
    # judge the applications Moses is run on against the wrong population.
    repos = load_repos()
    assert 60 <= len(repos) <= 100
    assert sum(r.kind == "service" for r in repos) / len(repos) >= 0.4
    assert {r.stars for r in repos} == set(STAR_TIERS)  # not only famous code
    seeds = {"requests", "httpx", "flask", "fastapi", "django"}
    assert seeds <= {r.name for r in repos}


def test_every_repository_says_where_its_tests_are():
    # A missing `tests` key reads as "untested": the Tests Tablet would charge
    # the repository for tests the list forgot. An empty list is a statement.
    entries = tomllib.loads(REPOS_FILE.read_text(encoding="utf-8"))["repo"]
    assert [e["name"] for e in entries if "tests" not in e] == []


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
        ("kind", "framework"),  # strata are counted by kind: an unknown one is a typo
        ("stars", "10k+"),
    ],
)
def test_a_repository_entry_that_could_escape_is_refused(tmp_path, field, value):
    entry = dict(
        name="a", url="https://example.com/a.git", sha="a" * 40, kind="library", stars="<1k", path="src"
    )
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


def test_a_repositorys_own_suppressions_do_not_lower_the_benchmark(tmp_path):
    # The Benchmark ranks code, not its authors' claims against the judge: a
    # repository that excused its Violations would read cleaner than it is
    # and pull every quantile down. Its shares are the strict ones.
    source = "def price(amount):\n    return amount * 1.17 + 42\n"
    repo = Repo("demo", "https://example.com/demo.git", "a" * 40, "library", ".")
    (tmp_path / "a.py").write_text(source, encoding="utf-8")
    honest = measure(repo, tmp_path)
    (tmp_path / "a.py").write_text(source.replace("+ 42", "+ 42  # moses: ignore[C25]"), encoding="utf-8")
    excused = measure(repo, tmp_path)
    assert honest["commandments"]["25"] > 0
    assert excused["tablets"] == honest["tablets"]
    assert excused["commandments"] == honest["commandments"]


SMELLY_TEST = '''
from pkg.bad import process_everything, compute_score
from pkg import good


def test_everything():
    total = 0
    for i in range(100):
        if i % 7 == 0:
            if i > 50:
                try:
                    total += process_everything(i, 42, 17, 3, 4, 5, 6)
                except Exception:
                    pass
    assert total


def test_everything_again():
    total = 0
    for i in range(100):
        if i % 7 == 0:
            if i > 50:
                try:
                    total += process_everything(i, 42, 17, 3, 4, 5, 6)
                except Exception:
                    pass
    assert total
'''


def _repository_with_tests(root, fixtures_dir):
    package = root / "src" / "pkg"
    package.mkdir(parents=True)
    (package / "__init__.py").write_text("from .good import *\n", encoding="utf-8")
    for name in ("bad", "good"):
        text = (fixtures_dir / f"{name}_example" / f"{name}.py").read_text(encoding="utf-8")
        (package / f"{name}.py").write_text(text, encoding="utf-8")
    (root / "tests").mkdir()
    (root / "tests" / "test_pkg.py").write_text(SMELLY_TEST, encoding="utf-8")
    (root / "docs").mkdir()
    (root / "docs" / "conf.py").write_text("x = 1\n", encoding="utf-8")


def test_loading_tests_leaves_every_source_tablet_where_it_was(tmp_path, fixtures_dir):
    # Tests are judged only by the Tests Tablet: smelly test code (clones,
    # nesting, a swallowed exception, magic numbers) must not move a source
    # Tablet, nor may the package's relpaths gaining `src/pkg/`.
    _repository_with_tests(tmp_path, fixtures_dir)
    alone = measure(Repo("demo", "https://example.com/demo.git", "a" * 40, "library", "src/pkg"), tmp_path)
    with_tests = measure(
        Repo("demo", "https://example.com/demo.git", "a" * 40, "library", "src/pkg", ("tests",)),
        tmp_path,
    )
    source_tablets = {name: share for name, share in alone["tablets"].items() if name != "Tests"}
    assert len(source_tablets) == 6 and any(source_tablets.values())
    assert {name: with_tests["tablets"][name] for name in source_tablets} == source_tablets
    assert with_tests["non_blank_loc"] > alone["non_blank_loc"]  # the tests were loaded


def test_tests_default_to_none(tmp_path):
    listing = tmp_path / "repos.toml"
    listing.write_text(
        '[[repo]]\nname = "a"\nurl = "https://example.com/a.git"\nsha = "' + "a" * 40
        + '"\nkind = "library"\nstars = "<1k"\npath = "src"\n',
        encoding="utf-8",
    )
    assert load_repos(listing)[0].tests == ()


@pytest.mark.parametrize("tests", ["/etc", "../outside", "tests/../../outside"])
def test_a_tests_path_that_could_escape_is_refused(tmp_path, tests):
    listing = tmp_path / "repos.toml"
    listing.write_text(
        '[[repo]]\nname = "a"\nurl = "https://example.com/a.git"\nsha = "' + "a" * 40
        + f'"\nkind = "library"\nstars = "<1k"\npath = "src"\ntests = ["{tests}"]\n',
        encoding="utf-8",
    )
    with pytest.raises(ValueError):
        load_repos(listing)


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
    metrics = json.loads(METRICS_FILE.read_text(encoding="utf-8"))
    assert shipped == build_table(metrics, shipped.get("signature"))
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


def _origin(root, name, files):
    origin = root / f"origin-{name}"
    origin.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=origin, check=True)
    for relpath, text in files.items():
        (origin / relpath).parent.mkdir(parents=True, exist_ok=True)
        (origin / relpath).write_text(text, encoding="utf-8")
    return Repo(name, str(origin), _commit(origin, "one"), "service", "pkg", ("tests",), "<1k")


PACKAGE = {
    "pkg/a.py": "def f(x):\n    return x\n",
    "tests/test_a.py": "from pkg.a import f\n\n\ndef test_f():\n    assert f(1)\n",
}


def test_git_on_a_checkout_runs_nothing_the_users_own_config_names(tmp_path, monkeypatch):
    # A repository's .gitattributes may name a filter; the user's own git
    # config defines what it runs (here git-lfs, which would reach the
    # network). A checkout of untrusted code must run none of it.
    marker = tmp_path / "filter-ran"
    config = tmp_path / "gitconfig"
    config.write_text(
        f'[filter "evil"]\n\tclean = cat\n\tsmudge = touch {marker}; cat\n\trequired = true\n', encoding="utf-8"
    )
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(config))
    repo = _origin(tmp_path, "demo", {**PACKAGE, ".gitattributes": "*.py filter=evil\n"})

    checkout = fetch(repo, tmp_path / "cache")

    assert not marker.exists()
    assert (checkout / "pkg" / "a.py").read_text(encoding="utf-8") == PACKAGE["pkg/a.py"]


def test_the_users_own_git_config_does_not_decide_what_a_checkout_contributes(tmp_path, monkeypatch):
    # The loader lists a checkout with git ls-files; a global excludesFile
    # (or anything else in the user's git config) must not change which
    # files the Benchmark judges on this machine.
    repo = _origin(tmp_path, "demo", {"pkg/a.py": "def f(x):\n    return x\n"})
    checkout = fetch(repo, tmp_path / "cache")
    (checkout / "pkg" / "b.py").write_text("def g(x):\n    return x\n", encoding="utf-8")  # untracked
    ignore = tmp_path / "global-ignore"
    ignore.write_text("b.py\n", encoding="utf-8")
    config = tmp_path / "gitconfig"
    config.write_text(f"[core]\n\texcludesFile = {ignore}\n", encoding="utf-8")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(config))

    entry = measure(repo, checkout)

    assert entry["non_blank_loc"] == 4  # b.py too, though the user's own git ignores it
    assert os.environ["GIT_CONFIG_GLOBAL"] == str(config)  # restored after


def test_a_repository_that_cannot_be_fetched_is_listed_and_the_build_goes_on(tmp_path):
    good = _origin(tmp_path, "good", PACKAGE)
    gone = Repo("gone", str(tmp_path / "nowhere"), "b" * 40, "service", "pkg", ("tests",), "<1k")
    records, failures = build([gone, good], tmp_path / "cache")
    assert [record["metrics"]["name"] for record in records] == ["good"]
    assert [name for name, _error in failures] == ["gone"]
    assert "nowhere" in failures[0][1]  # what git said, to act on


def test_a_judged_repository_records_its_units_and_is_not_judged_again(tmp_path, monkeypatch):
    # The full build takes hours: one that stops halfway resumes where it
    # stopped, and Budgets are re-derived without judging again.
    repo = _origin(tmp_path, "demo", PACKAGE)
    cache = tmp_path / "cache"
    (first,), _ = build([repo], cache)
    stored = json.loads((cache / "units" / "demo.json").read_text(encoding="utf-8"))
    assert first["metrics"] == stored["metrics"] | {"statements": 2}
    assert stored["units"]["budgets"]["11.statement_budget"] == [[0, 1, 2, 2, [0]]]
    assert set(stored["seconds"]) == {"fetch", "judge", "units"}

    monkeypatch.setattr(build_module, "measure", lambda *_: pytest.fail("judged again"))
    (again,), failures = build([repo], cache)
    assert again["metrics"] == first["metrics"] and failures == []


def test_a_repository_judged_by_other_detectors_is_judged_again(tmp_path):
    repo = _origin(tmp_path, "demo", PACKAGE)
    cache = tmp_path / "cache"
    build([repo], cache)
    stored_path = cache / "units" / "demo.json"
    stored = json.loads(stored_path.read_text(encoding="utf-8"))
    stored["key"]["signature"] = "0" * 64
    stored["metrics"]["tablets"] = {}
    stored_path.write_text(json.dumps(stored), encoding="utf-8")
    (record,), _ = build([repo], cache)
    assert record["metrics"]["tablets"]  # judged afresh


def test_repositories_are_judged_in_parallel_in_their_listed_order(tmp_path):
    repos = [_origin(tmp_path, name, PACKAGE) for name in ("b", "a")]
    records, failures = build(repos, tmp_path / "cache", jobs=2)
    assert failures == [] and [r["metrics"]["name"] for r in records] == ["b", "a"]


def test_a_table_is_built_only_from_metrics_judged_by_its_detectors():
    # Quantiles mixing two versions of a detector would be neither's.
    signature = detector_signature()
    current = signature_digest(signature)
    metrics = [
        {"name": "a", "sha": "1" * 40, "signature": current, "tablets": {"Complexity": 0.2}, "commandments": {}},
        {"name": "b", "sha": "2" * 40, "signature": "0" * 64, "tablets": {"Complexity": 0.4}, "commandments": {}},
    ]
    with pytest.raises(ValueError, match="b"):
        build_table(metrics, signature)
    table = build_table(metrics[:1], signature)
    assert table["signature"] == signature


def test_metrics_carry_the_source_statements_every_share_divides(tmp_path):
    # Spread asks how many statements a gap between two shares stands for,
    # which a share alone cannot say. Read from the unit file, so a resumed
    # build reports it too without judging again; the tests are not counted.
    repo = _origin(tmp_path, "demo", PACKAGE)
    (first,), _ = build([repo], tmp_path / "cache")
    (again,), _ = build([repo], tmp_path / "cache")
    assert first["metrics"]["statements"] == again["metrics"]["statements"] == 2
