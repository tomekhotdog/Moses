"""Build the Benchmark: fetch pinned repositories, judge them, write quantiles.

    python -m evals.benchmark.build [--only name,name]

Writes ``evals/benchmark/metrics.json`` (raw FlaggedShares per repository) and
``src/moses/data/benchmark.json`` (the quantile table Normalisation reads).
"""

from __future__ import annotations

import argparse
import json
import subprocess
import tomllib
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

from moses.config import Config
from moses.engine import run

HERE = Path(__file__).parent
REPOS_FILE = HERE / "repos.toml"
METRICS_FILE = HERE / "metrics.json"
CACHE_DIR = HERE / ".cache"
SHIPPED_TABLE = HERE.parent.parent / "src" / "moses" / "data" / "benchmark.json"
QUANTILE_COUNT = 21


@dataclass(frozen=True)
class Repo:
    name: str
    url: str
    sha: str
    kind: str
    path: str


def load_repos(path: Path = REPOS_FILE) -> list[Repo]:
    data = tomllib.loads(Path(path).read_text(encoding="utf-8"))
    return [Repo(**entry) for entry in data["repo"]]


def _git(args: list[str], cwd: Path) -> str:
    done = subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True)
    return done.stdout.strip()


def fetch(repo: Repo, cache: Path = CACHE_DIR) -> Path:
    """Check out exactly ``repo.sha`` under ``cache``; a no-op when already there."""
    checkout = cache / repo.name
    if (checkout / ".git").exists() and _git(["rev-parse", "HEAD"], checkout) == repo.sha:
        return checkout
    checkout.mkdir(parents=True, exist_ok=True)
    _git(["init", "-q"], checkout)
    _git(["fetch", "-q", "--depth", "1", repo.url, repo.sha], checkout)
    _git(["checkout", "-q", "FETCH_HEAD"], checkout)
    return checkout


def measure(repo: Repo, checkout: Path) -> dict:
    verdict = run(checkout / repo.path, Config())
    return {
        "name": repo.name,
        "sha": repo.sha,
        "kind": repo.kind,
        "non_blank_loc": verdict.overview["non_blank_loc"],
        "tablets": {
            t.name: round(t.flagged_share, 6) for t in verdict.tablets if t.flagged_share is not None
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


def build_table(metrics: list[dict]) -> dict:
    tablets: dict[str, list[float]] = defaultdict(list)
    commandments: dict[str, list[float]] = defaultdict(list)
    for entry in metrics:
        for name, share in entry["tablets"].items():
            tablets[name].append(share)
        for number, share in entry["commandments"].items():
            commandments[number].append(share)
    return {
        "provisional": True,
        "repositories": sorted(entry["name"] for entry in metrics),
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
