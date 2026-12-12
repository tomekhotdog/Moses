"""The scorer: judges a Codebase by its Tablets and builds a Verdict.

Pure-Python, deterministic, no network calls (#20 shells out to mutmut, only
under --deep). The Score is the unweighted mean of the measured Tablets'
scores; each Tablet is scored by the Normalisation of its FlaggedShare against
the Benchmark.
"""

from __future__ import annotations

import platform
import subprocess
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

from . import __version__
from .commandments._ast_helpers import parse_file
from .config import Config
from .loader import load_codebase
from .models import Codebase, TabletResult, Verdict, Violation, grade_for
from .normalisation import load_benchmark
from .suppressions import Suppressions
from .tablets import COMMANDMENT_NUMBERS, judge_tablets

HOTSPOT_LIMIT = 15


def _git_commit(root) -> str | None:
    try:
        out = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=str(root),
            capture_output=True,
            text=True,
            timeout=5,
        )
        if out.returncode == 0:
            return out.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        pass
    return None


def tablet_mean(tablets: list[TabletResult]) -> float | None:
    """The Score: the unweighted mean of the measured Tablets' scores; ``None``
    when no Tablet is measured."""
    return _mean([t.score for t in tablets if t.status == "measured"])


def strict_tablet_mean(tablets: list[TabletResult]) -> float | None:
    """The strict Score: the mean of the same Tablets' strict scores, which
    count suppressed Violations."""
    return _mean([t.strict_score for t in tablets if t.status == "measured"])


def _mean(scores: list[float | None]) -> float | None:
    present = [score for score in scores if score is not None]
    return sum(present) / len(present) if present else None


def hotspots(tablets: list[TabletResult], violations: list[Violation]) -> list[dict]:
    """Files ranked by their contribution to the Tablets' FlaggedShares. A
    file's part of a Tablet's share is what its flagged statements (or flagged
    mass) weigh in the Tablet's population; its contribution is the mean of its
    parts over the measured Tablets, as the Score is their mean: the share the
    Tablets would lose, on average, were the file clean."""
    measured = [t for t in tablets if t.status == "measured"]
    contribution: dict[str, float] = defaultdict(float)
    by_tablet: dict[str, dict[str, float]] = defaultdict(dict)
    for tablet in measured:
        for file, part in tablet.file_shares.items():
            contribution[file] += part / len(measured)
            by_tablet[file][tablet.name] = round(part, 4)
    hits: dict[str, Counter] = defaultdict(Counter)
    for v in violations:
        if not v.suppressed and v.file in contribution:
            hits[v.file][v.commandment] += 1
    ranked = sorted(contribution.items(), key=lambda item: (-item[1], item[0]))
    return [
        {
            "file": file,
            "contribution": round(share, 4),
            "tablets": by_tablet[file],
            "commandment_hits": dict(sorted(hits[file].items())),
        }
        for file, share in ranked[:HOTSPOT_LIMIT]
    ]


def _skipped_files(codebase: Codebase) -> list[dict]:
    """Files the loader could not read or found generated, and files that do
    not parse: no Commandment sees inside any of them."""
    unparsed = [
        {"file": f.relpath, "reason": "syntax_error"} for f in codebase.files if parse_file(f) is None
    ]
    return sorted(codebase.skipped + unparsed, key=lambda entry: entry["file"])


def _overview(codebase: Codebase) -> dict:
    return {
        "file_count": len(codebase.files),
        "loc": codebase.total_loc,
        "non_blank_loc": codebase.non_blank_loc,
        "language_mix": {"python": len(codebase.files)},
        "test_file_count": sum(1 for f in codebase.files if f.is_test),
        "excluded_file_count": codebase.excluded_count,
    }


def judge(path, config: Config | None = None) -> Verdict:
    """The Verdict on the tree at ``path``: under ``config`` when given,
    else under the configuration the project declares, found upward from
    ``path`` as ``moses judge`` finds it (``Config.discover``)."""
    return run(path, Config.discover(path) if config is None else config)


def run(path, config: Config | None = None) -> Verdict:
    """Judge the tree at ``path`` under ``config`` and return its Verdict.
    The configuration is taken as given: ``Config.discover(path)`` finds the
    one a project declares."""
    config = config or Config()
    codebase = load_codebase(path, config)
    suppressions = Suppressions.read(codebase.files, COMMANDMENT_NUMBERS)
    tablets, violations = judge_tablets(codebase, config, suppressions)
    ran = {row["number"] for t in tablets for row in t.commandments if row["status"] == "measured"}
    score = tablet_mean(tablets)
    return Verdict(
        score=score,
        strict_score=strict_tablet_mean(tablets),
        suppressions=suppressions.report(violations, ran),
        grade=None if score is None else grade_for(score),
        tablets=tablets,
        violations=violations,
        hotspots=hotspots(tablets, violations),
        skipped_files=_skipped_files(codebase),
        overview=_overview(codebase),
        meta={
            "tool_version": __version__,
            "timestamp": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "commit": _git_commit(codebase.root),
            "platform": platform.platform(),
            "deep": config.deep,
            "scope": Path(path).resolve().relative_to(codebase.root).as_posix(),
            "config": config.describe(),
            "discovery": codebase.discovery,
            "benchmark": load_benchmark().describe(),
        },
    )
