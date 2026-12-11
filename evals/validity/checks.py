"""ValiditySuite checks. Each returns a CheckResult; none of them raises on a
failed criterion — the suite reports first and gates later."""

from __future__ import annotations

import ast
import json
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable

from moses.engine import run

HERE = Path(__file__).parent
CORPUS = HERE.parent / "corpus"
BENCHMARK_METRICS = HERE.parent / "benchmark" / "metrics.json"
HELPER_SPLIT = HERE / "fixtures" / "helper_split"
TOLERANCE = 0.01
MIN_REPOSITORIES_TO_GATE_SPREAD = 20
# Narrower than this across the Benchmark: the Tablet tells repositories apart poorly.
MIN_TABLET_RANGE = 0.20


@dataclass(frozen=True)
class CheckResult:
    name: str
    passed: bool | None  # None: reported, not gated
    summary: str
    rows: list[tuple[str, ...]] = field(default_factory=list)

    @property
    def status(self) -> str:
        return {True: "PASS", False: "FAIL", None: "REPORTED"}[self.passed]


def pairwise_accuracy(pairs: Iterable[tuple[float | None, float | None]]) -> float | None:
    """Share of (better, worse) pairs a measure orders correctly. A tie, or a
    pair the measure could not score, counts half."""
    pairs = list(pairs)
    if not pairs:
        return None
    credit = 0.0
    for better, worse in pairs:
        if better is None or worse is None or better == worse:
            credit += 0.5
        elif better > worse:
            credit += 1.0
    return credit / len(pairs)


def tier_pairs(corpus: Path = CORPUS) -> list[tuple[Path, Path]]:
    """(clean, primitive) solutions for every question that has both tiers."""
    pairs = []
    for question in sorted(p for p in corpus.iterdir() if p.is_dir()):
        clean, primitive = question / "synth_clean.py", question / "synth_primitive.py"
        if clean.exists() and primitive.exists():
            pairs.append((clean, primitive))
    return pairs


def _tablet_mean(verdict) -> float | None:
    scores = [t.score for t in verdict.tablets if t.score is not None]
    return sum(scores) / len(scores) if scores else None


def beats_size(corpus: Path = CORPUS) -> CheckResult:
    """On pairs whose order is known by construction, the Score must order more
    of them correctly than code size alone does."""
    verdicts = [(run(clean), run(primitive)) for clean, primitive in tier_pairs(corpus)]
    if not verdicts:
        return CheckResult("Beats size", False, "no tier pairs in the corpus")
    measures = {
        "Score (v2)": lambda v: v.score,
        "Tablets (v3 preview)": _tablet_mean,
        "fewer LOC is better": lambda v: -v.overview["non_blank_loc"],
        "more LOC is better": lambda v: v.overview["non_blank_loc"],
    }
    accuracy = {
        name: pairwise_accuracy((measure(c), measure(p)) for c, p in verdicts)
        for name, measure in measures.items()
    }
    size = max(accuracy["fewer LOC is better"], accuracy["more LOC is better"])
    preview = accuracy["Tablets (v3 preview)"]
    unscored = sum(1 for c, p in verdicts if _tablet_mean(c) is None or _tablet_mean(p) is None)
    return CheckResult(
        "Beats size",
        preview > size,
        f"Tablets {preview:.2f} vs best size baseline {size:.2f} on {len(verdicts)} pairs "
        f"({unscored} with an unmeasured Tablet)",
        rows=[(name, f"{value:.2f}") for name, value in accuracy.items()],
    )


def _complexity_share(path: Path) -> float | None:
    for tablet in run(path).tablets:
        if tablet.name == "Complexity":
            return tablet.flagged_share
    return None


def helper_split(fixtures: Path = HELPER_SPLIT) -> CheckResult:
    """Extracting private helpers that only the caller uses must not improve
    Complexity."""
    before = _complexity_share(fixtures / "before.py")
    after = _complexity_share(fixtures / "after.py")
    if before is None or after is None:
        return CheckResult(
            "Helper-split invariance", False, "Complexity FlaggedShare not measured on the fixtures"
        )
    return CheckResult(
        "Helper-split invariance",
        after >= before - TOLERANCE,
        f"Complexity FlaggedShare {before:.3f} before, {after:.3f} after the split",
    )


def reformatted(source: str) -> str:
    """The same program as the formatter-free canonical text of its AST."""
    return ast.unparse(ast.parse(source)) + "\n"


def _shares(path: Path) -> dict[str, float]:
    return {t.name: t.flagged_share for t in run(path).tablets if t.flagged_share is not None}


def reformat_invariance(corpus: Path = CORPUS) -> CheckResult:
    """Reformatting must leave every FlaggedShare within the tolerance."""
    worst = (0.0, "", "")
    files = [path for pair in tier_pairs(corpus) for path in pair]
    with tempfile.TemporaryDirectory() as scratch:
        for index, path in enumerate(files):
            copy = Path(scratch) / f"{index}_{path.name}"
            copy.write_text(reformatted(path.read_text(encoding="utf-8")), encoding="utf-8")
            original, changed = _shares(path), _shares(copy)
            for name in original.keys() & changed.keys():
                gap = abs(original[name] - changed[name])
                if gap > worst[0]:
                    worst = (gap, f"{path.parent.name}/{path.name}", name)
    gap, where, tablet = worst
    detail = f" ({tablet} in {where})" if where else ""
    return CheckResult(
        "Reformat invariance",
        gap <= TOLERANCE,
        f"largest FlaggedShare change {gap:.3f}{detail} over {len(files)} files",
    )


def spread(metrics_file: Path = BENCHMARK_METRICS) -> CheckResult:
    """A Commandment that fires almost nowhere or almost everywhere carries no
    information, and neither does a Tablet whose FlaggedShare is nearly the
    same in every repository. Gated once the Benchmark is large enough."""
    if not metrics_file.exists():
        return CheckResult("Spread", None, "no Benchmark metrics yet")
    metrics = json.loads(metrics_file.read_text(encoding="utf-8"))
    rows, outside, narrow = [], [], []
    for name in sorted({name for entry in metrics for name in entry["tablets"]}):
        shares = [entry["tablets"][name] for entry in metrics if name in entry["tablets"]]
        low, high = min(shares), max(shares)
        rows.append((name, f"FlaggedShare {low:.3f} to {high:.3f}", f"range {high - low:.3f}"))
        if high - low < MIN_TABLET_RANGE:
            narrow.append(name)
    for number in sorted({n for entry in metrics for n in entry["commandments"]}, key=int):
        shares = [entry["commandments"].get(number, 0.0) for entry in metrics]
        firing = sum(1 for share in shares if share > 0)
        rows.append(
            (
                f"#{number}",
                f"fires in {firing} of {len(metrics)}",
                f"FlaggedShare {min(shares):.3f} to {max(shares):.3f}",
            )
        )
        if not 0.05 <= firing / len(metrics) <= 0.95:
            outside.append(f"#{number}")
    gated = len(metrics) >= MIN_REPOSITORIES_TO_GATE_SPREAD
    summary = (
        f"{len(metrics)} repositories; Tablets with a FlaggedShare range under "
        f"{MIN_TABLET_RANGE:.2f}: {', '.join(narrow) or 'none'}; "
        f"Commandments firing outside 5–95% of repositories: {', '.join(outside) or 'none'}"
    )
    return CheckResult("Spread", not (outside or narrow) if gated else None, summary, rows=rows)


ALL_CHECKS = (beats_size, helper_split, reformat_invariance, spread)


def render_report(results: list[CheckResult]) -> str:
    lines = [
        "# ValiditySuite report",
        "",
        "Generated by `python -m evals.validity`. PASS and FAIL are gated criteria;",
        "REPORTED ones are informational until the Benchmark is complete.",
        "",
        "| Criterion | Status | Summary |",
        "|---|---|---|",
    ]
    lines += [f"| {r.name} | {r.status} | {r.summary} |" for r in results]
    for r in results:
        if r.rows:
            # Markdown only draws a table under a header row and a delimiter row.
            width = max(len(row) for row in r.rows)
            lines += ["", f"## {r.name}", "", "|" + "  |" * width, "|" + "---|" * width]
            lines += ["| " + " | ".join(row) + " |" for row in r.rows]
    return "\n".join(lines) + "\n"
