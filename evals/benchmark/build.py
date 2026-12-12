"""Build the Benchmark: fetch pinned repositories, judge them, write quantiles.

    python -m evals.benchmark.build [--only name,name] [--jobs N] [--rejudge]

Writes ``evals/benchmark/metrics.json`` (raw FlaggedShares per repository) and
``src/moses/data/benchmark.json`` (the quantile table Normalisation reads,
signed with the detectors that produced it).

Each repository judged leaves ``.cache/units/<name>.json`` (gitignored): its
metrics, its per-unit values for every Budget (``evals.benchmark.units``),
and its run time. A repository whose unit file was written for the same
commit, paths and detectors is not judged again, so a build that stops
resumes where it stopped; ``--only`` judges just those repositories and
builds the table from every unit file that is current. A repository that
cannot be fetched or judged is listed and left out.
"""

from __future__ import annotations

import argparse
import ast
import hashlib
import json
import os
import re
import resource
import subprocess
import sys
import tomllib
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor, as_completed
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from functools import lru_cache
from pathlib import Path, PurePosixPath
from time import perf_counter

import moses
from moses import __version__
from moses.commandments import ALL_COMMANDMENTS
from moses.config import DEEP_ONLY, Config
from moses.loader import load_codebase
from moses.normalisation import signature_digest
from moses.suppressions import Suppressions
from moses.tablets import judge_tablets

from . import units as units_module

HERE = Path(__file__).parent
REPOS_FILE = HERE / "repos.toml"
METRICS_FILE = HERE / "metrics.json"
CACHE_DIR = HERE / ".cache"
SHIPPED_TABLE = HERE.parent.parent / "src" / "moses" / "data" / "benchmark.json"
QUANTILE_COUNT = 21
KINDS = ("library", "service", "tool")
STAR_TIERS = ("<1k", "1k-10k", ">10k")


@dataclass(frozen=True)
class Repo:
    name: str
    url: str
    sha: str
    kind: str  # one of KINDS: the Benchmark's strata
    path: str
    tests: tuple[str, ...] = ()  # test directories, declared as tests (``declared``)
    stars: str = ""  # one of STAR_TIERS, on the day the commit was pinned


def _stays_inside(part: str) -> bool:
    path = PurePosixPath(part)
    return bool(part) and not path.is_absolute() and ".." not in path.parts


def _checked(repo: Repo) -> Repo:
    """The list is project data, but its values reach git and the file system."""
    ok = (
        re.fullmatch(r"[\w.-]+", repo.name)
        and re.fullmatch(r"[0-9a-f]{40}", repo.sha)
        and repo.url.startswith("https://")
        and repo.kind in KINDS
        and repo.stars in STAR_TIERS
        and _stays_inside(repo.name)
        and _stays_inside(repo.path)
        and all(_stays_inside(part) for part in repo.tests)
    )
    if not ok:
        raise ValueError(f"not a pinned https repository with a relative path, a kind and a tier: {repo}")
    return repo


def load_repos(path: Path = REPOS_FILE) -> list[Repo]:
    data = tomllib.loads(Path(path).read_text(encoding="utf-8"))
    return [
        _checked(Repo(**(entry | {"tests": tuple(entry.get("tests", ()))})))
        for entry in data["repo"]
    ]


# A checkout is untrusted data. git runs on it with none of the user's own
# configuration: no filter (git-lfs would reach the network), no hook, no
# credential helper, no prompt.
_UNTRUSTED = {
    "GIT_CONFIG_GLOBAL": os.devnull,
    "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_TERMINAL_PROMPT": "0",
    "GIT_LFS_SKIP_SMUDGE": "1",
}
_SUSPECT = re.compile(r"hook|filter|lfs", re.IGNORECASE)


class FetchError(RuntimeError):
    """git failed on a repository, or said something it should have no
    reason to: the repository is left out of the build."""


def _git(args: list[str], cwd: Path) -> str:
    done = subprocess.run(
        ["git", "-c", f"core.hooksPath={os.devnull}", *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        env=os.environ | _UNTRUSTED,
    )
    if done.returncode != 0:
        raise FetchError(f"git {' '.join(args[:2])} failed: {done.stderr.strip()}")
    if _SUSPECT.search(done.stderr):
        raise FetchError(f"git {' '.join(args[:2])} mentioned a hook, filter or LFS: {done.stderr.strip()}")
    return done.stdout.strip()


def _head(checkout: Path) -> str | None:
    """The commit checked out in ``checkout``; ``None`` when nothing is (a
    fetch that stopped halfway leaves a repository without one)."""
    if not (checkout / ".git").exists():
        return None
    try:
        return _git(["rev-parse", "--verify", "-q", "HEAD"], checkout)
    except FetchError:
        return None


def fetch(repo: Repo, cache: Path = CACHE_DIR) -> Path:
    """Check out exactly ``repo.sha`` under ``cache``, fetching only when it is
    not already there. What is judged must be that commit and nothing else."""
    checkout = cache / repo.name
    if _head(checkout) != repo.sha:
        checkout.mkdir(parents=True, exist_ok=True)
        _git(["init", "-q"], checkout)
        _git(["fetch", "-q", "--depth", "1", "--", repo.url, repo.sha], checkout)
        _git(["checkout", "-q", "--force", "FETCH_HEAD"], checkout)
    stray = _git(["status", "--porcelain", "--ignored"], checkout)
    if stray:
        raise RuntimeError(f"{checkout} is not a clean checkout of {repo.sha}:\n{stray}")
    return checkout


# Test files by name, inside the judged package: colocated tests
# (``turbinia/*_test.py``) and test-named files in directories the entry does
# not list. A directory merely named ``test`` is not enough (``django/test``
# is library code).
NAMED_TESTS = ("test_*.py", "*_test.py", "conftest.py")


def declared(repo: Repo, checkout: Path) -> Config:
    """The configuration a repository is judged under, as a user would
    declare it in ``[tool.moses]``: the checkout is the project root, and
    its tests are the listed directories and the test-named files of the
    package."""
    tests = [f"{directory}/**" for directory in repo.tests]
    tests += [f"{repo.path}/**/{name}" for name in NAMED_TESTS]
    return Config(root=checkout, tests=tests)


@contextmanager
def _untrusted_git():
    """The loader lists a checkout's files with ``git ls-files``: while a
    checkout is judged, every git Moses runs has none of the user's own
    configuration, as the build's own git has none (``_UNTRUSTED``)."""
    saved = {key: os.environ.get(key) for key in _UNTRUSTED}
    os.environ.update(_UNTRUSTED)
    try:
        yield
    finally:
        for key, value in saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


def measure(repo: Repo, checkout: Path) -> dict:
    """Judge the package as a user's ``moses judge <path>`` would: its tests
    join it, and paths are relative to the repository root, so that a
    test's ``import package`` reaches the package. The shares are strict:
    the repository's own ``# moses: ignore`` comments are not honoured, so
    a repository that excused its Violations cannot pull the quantiles
    down."""
    config = declared(repo, checkout)
    with _untrusted_git():
        codebase = load_codebase(checkout / repo.path, config)
    tablets, _violations = judge_tablets(codebase, config, Suppressions())
    return {
        "name": repo.name,
        "sha": repo.sha,
        "kind": repo.kind,
        "stars": repo.stars,
        "signature": _detectors_digest(),
        "non_blank_loc": codebase.non_blank_loc,
        "tablets": {
            tablet.name: round(tablet.flagged_share, 6)
            for tablet in tablets
            if tablet.flagged_share is not None
        },
        "commandments": {
            str(row["number"]): row["flagged_share"]
            for t in tablets
            for row in t.commandments
            if row["flagged_share"] is not None
        },
    }


def quantiles(values: list[float], count: int = QUANTILE_COUNT) -> list[float]:
    """``count`` evenly spaced quantiles of ``values``, ascending."""
    if count < 2:
        raise ValueError("quantiles need both ends: count must be at least 2")
    ordered = sorted(values)
    if not ordered:
        return []
    top = len(ordered) - 1
    result = []
    for i in range(count):
        rank = i / (count - 1) * top
        low = int(rank)
        high = min(low + 1, top)
        result.append(round(ordered[low] + (ordered[high] - ordered[low]) * (rank - low), 6))
    return result


MOSES_SOURCE = Path(moses.__file__).parent
# What decides a share: the detectors and the Tablets, which Spans count
# (suppressions), and what decides which files are judged and which of them
# are tests (discovery, the declared configuration, the guess).
SIGNED_SOURCES = (
    "commandments/*.py",
    "code_index.py",
    "tablets.py",
    "suppressions.py",
    "loader.py",
    "models.py",
    "config.py",
)


def code_digest(text: str) -> str:
    """A digest of what Python code does: its syntax tree, so that comments
    and layout do not count as a change."""
    return hashlib.sha256(ast.dump(ast.parse(text)).encode("utf-8")).hexdigest()


def _plain(value):
    """A RuleConfig value as JSON writes it: a set in order."""
    if isinstance(value, (set, frozenset)):
        return sorted(value)
    return list(value) if isinstance(value, tuple) else value


def _rule_of(path: str) -> int | None:
    """The Commandment whose detector ``path`` is; ``None`` for a helper."""
    rule = re.fullmatch(r"commandments/c(\d+)_\w+\.py", path)
    return int(rule.group(1)) if rule else None


def detector_signature(root: Path = MOSES_SOURCE) -> dict:
    """What the Benchmark's FlaggedShares depend on: the code of every
    detector, its helpers and the Tablets, and every RuleConfig default. A
    detector that runs only with --deep is left out: the Benchmark is judged
    without it, so it measured no share there."""
    sources = {
        relpath: code_digest(path.read_text(encoding="utf-8"))
        for pattern in SIGNED_SOURCES
        for path in sorted(root.glob(pattern))
        if _rule_of(relpath := path.relative_to(root).as_posix()) not in DEEP_ONLY
    }
    defaults = {
        str(c.number): {key: _plain(value) for key, value in asdict(c.RuleConfig()).items()}
        for c in sorted(ALL_COMMANDMENTS, key=lambda c: c.number)
        if c.number not in DEEP_ONLY
    }
    return {"sources": sources, "defaults": defaults}


def _source_named(path: str, change: str) -> str:
    """``#11 source changed (commandments/c11_small_functions.py)``: a
    detector's file is named by its rule, any other file by its path."""
    rule = _rule_of(path)
    return f"#{rule} source {change} ({path})" if rule is not None else f"{path} source {change}"


def stale_parts(recorded: dict | None, current: dict) -> list[str]:
    """What changed between the signature a table was built with and
    ``current``, each part named by its rule: empty when nothing did."""
    if not recorded:
        return ["the table records no signature"]
    parts = []
    old, new = recorded["sources"], current["sources"]
    for path in sorted(old.keys() | new.keys()):
        if old.get(path) == new.get(path):
            continue
        change = "added" if path not in old else "removed" if path not in new else "changed"
        parts.append(_source_named(path, change))
    old, new = recorded["defaults"], current["defaults"]
    for number in sorted(old.keys() | new.keys(), key=int):
        fields_old, fields_new = old.get(number, {}), new.get(number, {})
        for field in sorted(fields_old.keys() | fields_new.keys()):
            before, after = fields_old.get(field, "unset"), fields_new.get(field, "unset")
            if before != after:
                parts.append(f"#{number} default {field}: {before} -> {after}")
    return parts


@lru_cache(maxsize=1)
def _detectors_digest() -> str:
    return signature_digest(detector_signature())


def _judged_key(repo: Repo) -> dict:
    """What a unit file must have been written for to be reused: the same
    commit and paths, the same detectors, the same unit extraction."""
    return {
        "sha": repo.sha,
        "path": repo.path,
        "tests": list(repo.tests),
        "signature": _detectors_digest(),
        "units": code_digest(Path(units_module.__file__).read_text(encoding="utf-8")),
    }


def _unit_file(repo: Repo, cache: Path) -> Path:
    return cache / "units" / f"{repo.name}.json"


def _summary(record: dict) -> dict:
    """A unit file without its units: what the build reports and tables. Its
    metrics carry from the units the source statements that every statement
    share divides, so that a gap between shares can be told in statements."""
    summary = {key: value for key, value in record.items() if key != "units"}
    summary["metrics"] = record["metrics"] | {"statements": record["units"]["statements"]}
    return summary


def _stored(repo: Repo, cache: Path) -> dict | None:
    """The unit file of ``repo``, if it was written for what would be judged now."""
    path = _unit_file(repo, cache)
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return _summary(record) if record.get("key") == _judged_key(repo) else None


def judge(repo: Repo, cache: Path = CACHE_DIR) -> dict:
    """Fetch, judge and measure the units of one repository; write its unit
    file and return it without the units."""
    started = perf_counter()
    checkout = fetch(repo, cache)
    fetched = perf_counter()
    entry = measure(repo, checkout)
    judged = perf_counter()
    with _untrusted_git():
        codebase = load_codebase(checkout / repo.path, declared(repo, checkout))
    units = units_module.measure_units(codebase)
    done = perf_counter()
    scale = 1 if sys.platform == "darwin" else 1024  # ru_maxrss: bytes on macOS, KiB elsewhere
    record = {
        "name": repo.name,
        "key": _judged_key(repo),
        "seconds": {
            "fetch": round(fetched - started, 2),
            "judge": round(judged - fetched, 2),
            "units": round(done - judged, 2),
        },
        "peak_rss_mb": round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * scale / 2**20),
        "metrics": entry,
        "units": units,
    }
    path = _unit_file(repo, cache)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(record, separators=(",", ":")), encoding="utf-8")
    return _summary(record)


def _judge_or_fail(repo: Repo, cache: Path) -> tuple[dict | None, str | None]:
    """``judge`` that reports a failure instead of raising it: one repository
    must not stop a build of eighty."""
    try:
        return judge(repo, cache), None
    except Exception as error:  # noqa: BLE001 - listed, and the build goes on
        return None, f"{type(error).__name__}: {error}"


def build(
    repos: list[Repo],
    cache: Path = CACHE_DIR,
    *,
    jobs: int = 1,
    only: set[str] | None = None,
    rejudge: bool = False,
    log=lambda _line: None,
) -> tuple[list[dict], list[tuple[str, str]]]:
    """The unit file summary of every repository, in listed order, and the
    (name, error) of every repository left out. A repository is judged when
    it has no current unit file, or when ``rejudge`` is set; with ``only``,
    no other is judged, and one without a current unit file is left out."""
    records: dict[str, dict] = {}
    failures: dict[str, str] = {}
    todo = []
    for repo in repos:
        stored = None if rejudge and (only is None or repo.name in only) else _stored(repo, cache)
        if stored is not None:
            records[repo.name] = stored
        elif only is None or repo.name in only:
            todo.append(repo)
        else:
            failures[repo.name] = "not judged: no unit file for this commit and these detectors"

    def settle(repo: Repo, record: dict | None, error: str | None) -> None:
        if record is None:
            failures[repo.name] = error
            log(f"{repo.name}: FAILED {error}")
        else:
            records[repo.name] = record
            log(f"{repo.name}: {record['seconds']} peak {record['peak_rss_mb']} MB")

    if jobs <= 1:
        for repo in todo:
            settle(repo, *_judge_or_fail(repo, cache))
    else:
        # A fresh process per repository: memory goes back after each, and its
        # peak is that repository's own.
        with ProcessPoolExecutor(max_workers=jobs, max_tasks_per_child=1) as pool:
            pending = {pool.submit(_judge_or_fail, repo, cache): repo for repo in todo}
            for future in as_completed(pending):
                try:
                    outcome = future.result()
                except Exception as error:  # noqa: BLE001 - a worker killed (out of memory) is listed too
                    outcome = (None, f"{type(error).__name__}: {error}")
                settle(pending[future], *outcome)
    ordered = [records[r.name] for r in repos if r.name in records]
    return ordered, [(r.name, failures[r.name]) for r in repos if r.name in failures]


def _name(entry: dict) -> str:
    return entry["name"]


def build_table(metrics: list[dict], signature: dict | None = None) -> dict:
    """The shipped table: which commits were judged, by which Moses, and the
    quantiles of their FlaggedShares. With ``signature``, the table is signed
    with the detectors that judged every repository, and refused when any was
    judged by others."""
    if signature is not None:
        digest = signature_digest(signature)
        others = [entry["name"] for entry in metrics if entry.get("signature") != digest]
        if others:
            raise ValueError(f"judged by other detectors than the signature's: {', '.join(others)}")
    tablets: dict[str, list[float]] = defaultdict(list)
    commandments: dict[str, list[float]] = defaultdict(list)
    for entry in metrics:
        for name, share in entry["tablets"].items():
            tablets[name].append(share)
        for number, share in entry["commandments"].items():
            commandments[number].append(share)
    table = {
        "provisional": True,
        "moses_version": __version__,
        "repositories": {entry["name"]: entry["sha"] for entry in sorted(metrics, key=_name)},
        "tablets": {name: quantiles(values) for name, values in sorted(tablets.items())},
        "commandments": {
            number: quantiles(values)
            for number, values in sorted(commandments.items(), key=lambda item: int(item[0]))
        },
    }
    if signature is not None:
        table["signature"] = signature
    return table


def _report(records: list[dict], failures: list[tuple[str, str]], wall: float) -> str:
    lines = [f"{'repository':<28}{'fetch':>8}{'judge':>8}{'units':>8}{'peak MB':>9}"]
    for record in records:
        s = record["seconds"]
        lines.append(
            f"{record['name']:<28}{s['fetch']:>8.1f}{s['judge']:>8.1f}{s['units']:>8.1f}"
            f"{record['peak_rss_mb']:>9}"
        )
    totals = {key: sum(r["seconds"][key] for r in records) for key in ("fetch", "judge", "units")}
    lines.append(
        f"{'total (summed)':<28}{totals['fetch']:>8.1f}{totals['judge']:>8.1f}{totals['units']:>8.1f}"
    )
    lines.append(f"wall time {wall:.0f} s; {len(records)} judged, {len(failures)} left out")
    lines.extend(f"LEFT OUT {name}: {error}" for name, error in failures)
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--only", help="comma-separated repository names: judge only these")
    parser.add_argument("--jobs", type=int, default=1, help="repositories judged at once")
    parser.add_argument("--rejudge", action="store_true", help="judge even where a unit file is current")
    args = parser.parse_args(argv)
    started = perf_counter()
    records, failures = build(
        load_repos(),
        jobs=args.jobs,
        only=set(args.only.split(",")) if args.only else None,
        rejudge=args.rejudge,
        log=lambda line: print(line, flush=True),
    )
    metrics = [record["metrics"] for record in records]
    METRICS_FILE.write_text(json.dumps(metrics, indent=2) + "\n", encoding="utf-8")
    table = build_table(metrics, detector_signature())
    SHIPPED_TABLE.write_text(json.dumps(table, indent=2) + "\n", encoding="utf-8")
    print(_report(records, failures, perf_counter() - started))
    print(f"wrote {METRICS_FILE} and {SHIPPED_TABLE}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
