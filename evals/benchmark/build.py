"""Build the Benchmark: fetch pinned repositories, judge them, write quantiles.

    python -m evals.benchmark.build [--only name,name]

Writes ``evals/benchmark/metrics.json`` (raw FlaggedShares per repository) and
``src/moses/data/benchmark.json`` (the quantile table Normalisation reads).
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import tomllib
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from moses import __version__
from moses.config import Config
from moses.engine import run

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
    tests: tuple[str, ...] = ()  # judged with ``path``, by the Tests Tablet alone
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


def _git(args: list[str], cwd: Path) -> str:
    done = subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True)
    return done.stdout.strip()


def fetch(repo: Repo, cache: Path = CACHE_DIR) -> Path:
    """Check out exactly ``repo.sha`` under ``cache``, fetching only when it is
    not already there. What is judged must be that commit and nothing else."""
    checkout = cache / repo.name
    if not ((checkout / ".git").exists() and _git(["rev-parse", "HEAD"], checkout) == repo.sha):
        checkout.mkdir(parents=True, exist_ok=True)
        _git(["init", "-q"], checkout)
        _git(["fetch", "-q", "--depth", "1", "--", repo.url, repo.sha], checkout)
        _git(["checkout", "-q", "--force", "FETCH_HEAD"], checkout)
    stray = _git(["status", "--porcelain", "--ignored"], checkout)
    if stray:
        raise RuntimeError(f"{checkout} is not a clean checkout of {repo.sha}:\n{stray}")
    return checkout


def measure(repo: Repo, checkout: Path) -> dict:
    """Judge the package together with its tests, from the repository root,
    so that a test's ``import package`` reaches the package."""
    verdict = run(checkout, Config(), include=[repo.path, *repo.tests])
    return {
        "name": repo.name,
        "sha": repo.sha,
        "kind": repo.kind,
        "non_blank_loc": verdict.overview["non_blank_loc"],
        "tablets": {
            tablet.name: round(tablet.flagged_share, 6)
            for tablet in verdict.tablets
            if tablet.flagged_share is not None
        },
        "commandments": {
            str(row["number"]): row["flagged_share"]
            for t in verdict.tablets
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


def _name(entry: dict) -> str:
    return entry["name"]


def build_table(metrics: list[dict]) -> dict:
    """The shipped table: which commits were judged, by which Moses, and the
    quantiles of their FlaggedShares."""
    tablets: dict[str, list[float]] = defaultdict(list)
    commandments: dict[str, list[float]] = defaultdict(list)
    for entry in metrics:
        for name, share in entry["tablets"].items():
            tablets[name].append(share)
        for number, share in entry["commandments"].items():
            commandments[number].append(share)
    return {
        "provisional": True,
        "moses_version": __version__,
        "repositories": {entry["name"]: entry["sha"] for entry in sorted(metrics, key=_name)},
        "tablets": {name: quantiles(values) for name, values in sorted(tablets.items())},
        "commandments": {
            number: quantiles(values)
            for number, values in sorted(commandments.items(), key=lambda item: int(item[0]))
        },
    }


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--only", help="comma-separated repository names")
    args = parser.parse_args(argv)
    repos = load_repos()
    if args.only:
        wanted = set(args.only.split(","))
        repos = [r for r in repos if r.name in wanted]
    metrics = []
    for repo in repos:
        print(f"{repo.name}: fetching {repo.sha[:12]}", flush=True)
        entry = measure(repo, fetch(repo))
        print(f"{repo.name}: {entry['tablets']}", flush=True)
        metrics.append(entry)
    METRICS_FILE.write_text(json.dumps(metrics, indent=2) + "\n", encoding="utf-8")
    SHIPPED_TABLE.write_text(json.dumps(build_table(metrics), indent=2) + "\n", encoding="utf-8")
    print(f"wrote {METRICS_FILE} and {SHIPPED_TABLE}")


if __name__ == "__main__":
    main()
