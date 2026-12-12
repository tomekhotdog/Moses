"""ValiditySuite checks. Each returns a CheckResult; none of them raises on a
failed criterion — the suite reports first and gates later."""

from __future__ import annotations

import ast
import io
import json
import math
import statistics
import tempfile
import tokenize
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Iterable

from moses.config import Config
from moses.engine import run
from moses.tablets import tablet_of

HERE = Path(__file__).parent
CORPUS = HERE.parent / "corpus"
BENCHMARK_METRICS = HERE.parent / "benchmark" / "metrics.json"
# scb-check's readings of the Benchmark (python -m evals.benchmark.scb).
SCB_READINGS = HERE.parent / "benchmark" / "scb.json"
HELPER_SPLIT = HERE / "fixtures" / "helper_split"
# Moses' own source: real modules, with functions large enough to sit near a
# Budget, which the short corpus solutions never are.
SOURCES = HERE.parent.parent / "src" / "moses"
INJECTION = HERE / "fixtures" / "injection"
# Framework idioms as their documentation writes them: one file each.
IDIOMS = HERE / "fixtures" / "idioms"
# What is added to a module that has no Violation, and the Tablet that must see it.
INJECTIONS = {
    "a clone": ("clone.py", "Duplication"),
    "a swallowed failure": ("swallowed_failure.py", "ErrorHandling"),
    "dead code": ("dead_code.py", "Hygiene"),
    "a narration comment": ("narration_comment.py", "Hygiene"),
    "a train wreck": ("train_wreck.py", "ModuleDesign"),
    "a class of unrelated methods": ("unrelated_methods.py", "ModuleDesign"),
    "magic numbers": ("magic_numbers.py", "Clarity"),
    "a mixed command and query": ("command_query.py", "Clarity"),
}
MAX_SIDE_EFFECT = 1.0  # points another Tablet's score may move
TOLERANCE = 0.01
# Fewer repositories than this decide nothing about the Benchmark.
MIN_REPOSITORIES = 20
# The q1 and q3 repositories of a Tablet must be at least this many flagged
# statements apart in a median-sized repository: not one or two Violations.
MIN_SPREAD_STATEMENTS = 20
# Spearman with scb-check's matching measure at least this.
MIN_AGREEMENT = 0.6


@dataclass(frozen=True)
class CheckResult:
    name: str
    passed: bool | None  # None: the data cannot decide it (REPORTED)
    summary: str
    rows: list[tuple[str, ...]] = field(default_factory=list)
    gated: bool = False  # set by run_checks: a gated criterion that does not pass fails --gate

    @property
    def status(self) -> str:
        return {True: "PASS", False: "FAIL", None: "REPORTED"}[self.passed]


def tier_pairs(corpus: Path = CORPUS) -> list[tuple[Path, Path]]:
    """(clean, primitive) solutions for every question that has both tiers."""
    pairs = []
    for question in sorted(p for p in corpus.iterdir() if p.is_dir()):
        clean, primitive = question / "synth_clean.py", question / "synth_primitive.py"
        if clean.exists() and primitive.exists():
            pairs.append((clean, primitive))
    return pairs


def _outcome(better: float | None, worse: float | None) -> int:
    """1 when a measure orders the pair correctly, -1 when wrongly, 0 on a tie
    or when it could not score one of the two."""
    if better is None or worse is None or better == worse:
        return 0
    return 1 if better > worse else -1


def sign_test(wins: int, losses: int) -> float:
    """Two-sided exact probability of a split at least this uneven between two
    measures that are in truth equally good (pairs they agree on say nothing)."""
    decided = wins + losses
    if not decided:
        return 1.0
    tail = sum(math.comb(decided, k) for k in range(min(wins, losses) + 1))
    return min(1.0, 2 * tail / 2**decided)


def _flagged(verdict) -> float | None:
    shares = [t.flagged_share for t in verdict.tablets if t.flagged_share is not None]
    return -sum(shares) / len(shares) if shares else None


MEASURES = {
    "Score": lambda v: v.score,
    "mean FlaggedShare, lower is better": _flagged,
    "fewer LOC is better": lambda v: -v.overview["non_blank_loc"],
    "more LOC is better": lambda v: v.overview["non_blank_loc"],
}
SIZE = ("fewer LOC is better", "more LOC is better")
SIGNIFICANT = 0.05


def beats_size(corpus: Path = CORPUS) -> CheckResult:
    """On pairs whose order is known by construction, the Score must order more
    of them correctly than code size alone does, by more than chance would.
    Size gets whichever direction serves it better on this corpus."""
    verdicts = [(run(clean), run(primitive)) for clean, primitive in tier_pairs(corpus)]
    if not verdicts:
        return CheckResult("Beats size", False, "no tier pairs in the corpus")
    outcomes = {
        name: [_outcome(measure(clean), measure(primitive)) for clean, primitive in verdicts]
        for name, measure in MEASURES.items()
    }
    right = {name: sum(1 for outcome in each if outcome > 0) for name, each in outcomes.items()}
    size_name = max(SIZE, key=lambda name: sum(outcomes[name]))
    score, size = outcomes["Score"], outcomes[size_name]
    wins = sum(1 for ours, theirs in zip(score, size) if ours > theirs)
    losses = sum(1 for ours, theirs in zip(score, size) if ours < theirs)
    chance = sign_test(wins, losses)
    if chance < SIGNIFICANT:
        passed, reading = wins > losses, "more than chance"
    else:
        passed, reading = None, "too few to tell them apart"
    return CheckResult(
        "Beats size",
        passed,
        f"The Score orders {right['Score']} of {len(verdicts)} pairs correctly, "
        f"'{size_name}' {right[size_name]}; they differ on {wins + losses} "
        f"({wins} for the Score, {losses} for size; p = {chance:.2f}: {reading})",
        rows=[
            (name, f"{right[name]} right", f"{each.count(0)} tied", f"{each.count(-1)} wrong")
            for name, each in outcomes.items()
        ],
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
    """The same program re-printed from its syntax tree: comments gone, every
    statement on one line. A harsher change than any formatter makes."""
    return ast.unparse(ast.parse(source)) + "\n"


def without_comments(source: str) -> str:
    """The same text with its comments removed and nothing else touched."""
    tokens = tokenize.generate_tokens(io.StringIO(source).readline)
    return tokenize.untokenize(token for token in tokens if token.type != tokenize.COMMENT)


def _with_a_line_before_every_statement(source: str, text: str) -> str:
    """``text`` on a line of its own above each line that begins a statement,
    indented like it. A statement begins a logical line, so the line above is
    never inside a string or a bracket."""
    indents: dict[int, int] = {}
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.stmt):
            indents[node.lineno] = min(node.col_offset, indents.get(node.lineno, node.col_offset))
    out = []
    for number, line in enumerate(source.split("\n"), start=1):
        indent = indents.get(number)
        if indent is not None and not line[:indent].strip():
            out.append((" " * indent + text).rstrip())
        out.append(line)
    return "\n".join(out)


def spaced_out(source: str) -> str:
    return _with_a_line_before_every_statement(source, "")


def commented(source: str) -> str:
    return _with_a_line_before_every_statement(source, "# why the next line is here")


TRANSFORMS = {
    "comments removed": without_comments,
    "re-printed from the AST": reformatted,
    "a blank line before every statement": spaced_out,
    "a comment before every statement": commented,
}


# The transforms delete or add comments, so the Commandments that judge
# comments would report a real change, not a change of layout.
JUDGES_COMMENTS = [17, 34]


def _shares(path: Path) -> dict[str, float]:
    verdict = run(path, Config().with_overrides(disable=JUDGES_COMMENTS))
    return {t.name: t.flagged_share for t in verdict.tablets if t.flagged_share is not None}


def _largest_changes(files: list[Path], transform) -> list[tuple[float, str, str]]:
    """Per file, the largest FlaggedShare change the transform causes:
    (change, file, Tablet). Files with no measured Tablet are left out."""
    changes = []
    with tempfile.TemporaryDirectory() as scratch:
        for index, path in enumerate(files):
            copy = Path(scratch) / f"{index}_{path.name}"
            copy.write_text(transform(path.read_text(encoding="utf-8")), encoding="utf-8")
            original, changed = _shares(path), _shares(copy)
            gaps = [
                (abs(original[name] - changed[name]), f"{path.parent.name}/{path.name}", name)
                for name in original.keys() & changed.keys()
            ]
            if gaps:
                changes.append(max(gaps))
    return changes


def reformat_invariance(corpus: Path = CORPUS) -> CheckResult:
    """A change of layout that leaves the program alone must leave every
    FlaggedShare within the tolerance."""
    files = [path for pair in tier_pairs(corpus) for path in pair]
    if corpus == CORPUS:
        files += sorted(SOURCES.rglob("*.py"))
    rows, worst, measured = [], (0.0, "", ""), 0
    for name, transform in TRANSFORMS.items():
        changes = _largest_changes(files, transform)
        measured = max(measured, len(changes))
        largest = max(changes, default=(0.0, "", ""))
        over = sum(1 for gap, _where, _tablet in changes if gap > TOLERANCE)
        rows.append(
            (name, f"largest change {largest[0]:.3f}", f"{over} of {len(changes)} files over")
        )
        worst = max(worst, largest)
    if not measured:
        return CheckResult("Reformat invariance", False, "no file with a measured Tablet")
    gap, where, tablet = worst
    return CheckResult(
        "Reformat invariance",
        gap <= TOLERANCE,
        f"largest FlaggedShare change {gap:.3f} ({tablet} in {where}) over {measured} files; "
        f"tolerance {TOLERANCE}",
        rows=rows,
    )


def _quartiles(values: list[float]) -> tuple[float, float]:
    if len(values) < 2:
        return values[0], values[0]
    q1, _median, q3 = statistics.quantiles(values, n=4, method="inclusive")
    return q1, q3


def _read_metrics(metrics_file: Path) -> list[dict] | None:
    if not metrics_file.exists():
        return None
    return json.loads(metrics_file.read_text(encoding="utf-8"))


def spread(metrics_file: Path = BENCHMARK_METRICS) -> CheckResult:
    """A Tablet's score is a repository's rank among the Benchmark's shares,
    so across the Benchmark its scores spread whatever the shares are. What
    can fail is resolution: when the q1 and q3 repositories' shares differ by
    a few statements of a median-sized repository, a few Violations carry a
    repository across half the Benchmark, and its score is noise. Each
    Tablet's q1–q3 FlaggedShare width, in statements of the median
    repository, must reach ``MIN_SPREAD_STATEMENTS``. Complexity shares
    FunctionMass, not statements; its width is read in statements alike.
    Commandments are reported: one firing in every repository is a common
    smell, not a defect. Gated once the Benchmark is large enough."""
    metrics = _read_metrics(metrics_file)
    if metrics is None:
        return CheckResult("Spread", None, "no Benchmark metrics yet")
    sizes = [entry["statements"] for entry in metrics if "statements" in entry]
    if len(sizes) < len(metrics):
        return CheckResult(
            "Spread",
            False,
            f"{len(metrics) - len(sizes)} repositories without their source statements in "
            f"{metrics_file.name}: rebuild it with python -m evals.benchmark.build",
        )
    median, smallest = statistics.median(sizes), min(sizes)
    rows, narrow = [], []
    for name in sorted({name for entry in metrics for name in entry["tablets"]}):
        q1, q3 = _quartiles([entry["tablets"][name] for entry in metrics if name in entry["tablets"]])
        width = q3 - q1
        rows.append(
            (
                name,
                f"FlaggedShare q1 {q1:.4f} to q3 {q3:.4f}",
                f"{width * median:.1f} statements at the median size ({median:,.0f}), "
                f"{width * smallest:.1f} at the smallest ({smallest:,})",
            )
        )
        if width * median < MIN_SPREAD_STATEMENTS:
            narrow.append(name)
    for number in sorted({n for entry in metrics for n in entry["commandments"]}, key=int):
        shares = [entry["commandments"][number] for entry in metrics if number in entry["commandments"]]
        firing = sum(1 for share in shares if share > 0)
        rows.append(
            (
                f"#{number}",
                f"fires in {firing} of {len(shares)}",
                f"FlaggedShare min {min(shares):.3f}, median {statistics.median(shares):.3f}, "
                f"max {max(shares):.3f}",
            )
        )
    gated = len(metrics) >= MIN_REPOSITORIES
    caveat = "" if gated else f" (under {MIN_REPOSITORIES}: indicative only)"
    summary = (
        f"{len(metrics)} repositories{caveat}, median {median:,.0f} source statements; "
        f"Tablets whose q1–q3 FlaggedShare width is under {MIN_SPREAD_STATEMENTS} statements: "
        f"{', '.join(narrow) or 'none'}; Commandments reported, not gated"
    )
    return CheckResult("Spread", not narrow if gated else None, summary, rows=rows)


def _ranks(values: list[float]) -> list[float]:
    """1-based ranks; tied values share the average of their ranks."""
    order = sorted(range(len(values)), key=values.__getitem__)
    ranks = [0.0] * len(values)
    start = 0
    while start < len(order):
        stop = start
        while stop + 1 < len(order) and values[order[stop + 1]] == values[order[start]]:
            stop += 1
        for index in order[start : stop + 1]:
            ranks[index] = (start + stop) / 2 + 1
        start = stop + 1
    return ranks


def spearman(xs: list[float], ys: list[float]) -> float | None:
    """Spearman's rank correlation; ``None`` when either side is constant,
    which orders nothing."""
    rx, ry = _ranks(list(xs)), _ranks(list(ys))
    mx, my = statistics.fmean(rx), statistics.fmean(ry)
    dx, dy = [r - mx for r in rx], [r - my for r in ry]
    spread_x, spread_y = sum(d * d for d in dx), sum(d * d for d in dy)
    if not spread_x or not spread_y:
        return None
    return sum(a * b for a, b in zip(dx, dy)) / math.sqrt(spread_x * spread_y)


def _clone_ratio(reading: dict) -> float | None:
    return reading["clone_loc"] / reading["total_loc"] if reading["total_loc"] else None


# (Moses' Tablet, scb-check's measure, how to read it, gated)
CONVERGENCES = (
    ("Complexity", "erosion", lambda reading: reading["erosion"], True),
    ("Duplication", "clone ratio", _clone_ratio, True),
    ("Complexity", "cog_erosion", lambda reading: reading["cog_erosion"], False),
)


def _largest_rank_gaps(names: list[str], xs: list[float], ys: list[float], count: int = 5) -> str:
    rx, ry = _ranks(xs), _ranks(ys)
    gaps = sorted(range(len(names)), key=lambda i: (-abs(rx[i] - ry[i]), names[i]))[:count]
    listed = ", ".join(f"{names[i]} ({xs[i]:.3f} vs {ys[i]:.3f})" for i in gaps)
    return f"largest rank gaps (Moses vs scb-check): {listed}"


def convergent(metrics_file: Path = BENCHMARK_METRICS, scb_file: Path = SCB_READINGS) -> CheckResult:
    """Moses' Complexity and Duplication must order the Benchmark as an
    independent tool does: SlopCodeBench's ``scb-check``, whose erosion is
    the mass share of high-complexity functions and whose clone ratio is
    cloned lines over lines. Spearman of at least ``MIN_AGREEMENT`` each;
    cognitive erosion against Complexity is shown for information. Only
    readings of the commit Moses judged are compared."""
    metrics = _read_metrics(metrics_file)
    if metrics is None or not scb_file.exists():
        return CheckResult(
            "Convergent", None, "no Benchmark metrics or scb-check readings: run python -m evals.benchmark.scb"
        )
    table = json.loads(scb_file.read_text(encoding="utf-8"))
    readings = table["repositories"]
    left_out = [f"{name} ({error})" for name, error in table.get("failures", {}).items()]
    paired = []
    for entry in metrics:
        reading = readings.get(entry["name"])
        if reading is None:
            if entry["name"] not in table.get("failures", {}):
                left_out.append(f"{entry['name']} (not read)")
        elif reading["sha"] != entry["sha"]:
            left_out.append(f"{entry['name']} (read on another commit)")
        else:
            paired.append((entry, reading))
    rows, readings_of, failing, gated_counts = [], [], [], {}
    for tablet, measure, read, gated in CONVERGENCES:
        pairs = [
            (entry["name"], entry["tablets"][tablet], read(reading))
            for entry, reading in paired
            if tablet in entry["tablets"] and read(reading) is not None
        ]
        names, xs, ys = [p[0] for p in pairs], [p[1] for p in pairs], [p[2] for p in pairs]
        rho = spearman(xs, ys) if len(pairs) > 1 else None
        shown = "undefined" if rho is None else f"{rho:.2f}"
        readings_of.append(f"{tablet} vs {measure} {shown}" + ("" if gated else " (reported)"))
        if gated:
            gated_counts[f"{tablet} vs {measure}"] = len(pairs)
            if rho is None or rho < MIN_AGREEMENT:
                failing.append(f"{tablet} vs {measure}")
        rows.append(
            (
                f"{tablet} vs {measure}",
                f"Spearman {shown} over {len(pairs)}",
                f"at least {MIN_AGREEMENT}" if gated else "reported",
                _largest_rank_gaps(names, xs, ys),
            )
        )
    # Each gated comparison drops the pairs it cannot read: decide on the
    # one left with fewest, not on how many repositories were paired.
    fewest = min(gated_counts, key=gated_counts.get)
    decided = gated_counts[fewest] >= MIN_REPOSITORIES
    caveat = (
        ""
        if decided
        else f" ({fewest} over {gated_counts[fewest]}, under {MIN_REPOSITORIES}: indicative only)"
    )
    summary = (
        f"Spearman over {len(paired)} repositories{caveat} against {table.get('tool', 'scb-check')}: "
        f"{', '.join(readings_of)}; criterion at least {MIN_AGREEMENT}"
        + (f"; not compared: {', '.join(left_out)}" if left_out else "")
    )
    return CheckResult("Convergent", not failing if decided else None, summary, rows=rows)


def _scores(source: str, test: str) -> dict[str, float]:
    """Tablet scores of ``billing.py`` judged beside its test, which keeps
    the Tests Tablet at 100: a Codebase without tests scores 0 there."""
    with tempfile.TemporaryDirectory() as scratch:
        (Path(scratch) / "billing.py").write_text(source, encoding="utf-8")
        (Path(scratch) / "test_billing.py").write_text(test, encoding="utf-8")
        return {t.name: t.score for t in run(scratch).tablets if t.score is not None}


def injection(fixtures: Path = INJECTION) -> CheckResult:
    """A smell added to clean code must lower the score of its own Tablet and
    leave the others where they were: a Tablet that does not react is blind,
    and one that reacts to another's smell bills it twice."""
    base = (fixtures / "base.py").read_text(encoding="utf-8")
    test = (fixtures / "test_billing.py").read_text(encoding="utf-8")
    clean = _scores(base, test)
    spoiled = sorted(name for name, score in clean.items() if score < 100.0)
    if spoiled or not clean:
        return CheckResult(
            "Injection", False, f"the base fixture is not clean: {', '.join(spoiled) or 'no Tablet'}"
        )
    rows, failed = [], []
    for name, (snippet, tablet) in INJECTIONS.items():
        after = _scores(base + "\n\n" + (fixtures / snippet).read_text(encoding="utf-8"), test)
        own = after.get(tablet)
        others = {other: abs(after.get(other, 0.0) - clean[other]) for other in clean if other != tablet}
        worst = max(others, key=others.get, default="")
        seen = own is not None and tablet in clean and own < clean[tablet]
        if not seen or others.get(worst, 0.0) > MAX_SIDE_EFFECT:
            failed.append(name)
        rows.append(
            (
                name,
                f"{tablet} {clean.get(tablet, float('nan')):.1f} to "
                + ("not measured" if own is None else f"{own:.1f}"),
                f"largest move elsewhere {others.get(worst, 0.0):.1f} ({worst})" if worst else "",
            )
        )
    summary = (
        f"{len(INJECTIONS) - len(failed)} of {len(INJECTIONS)} injected smells lower their own "
        f"Tablet and move no other by more than {MAX_SIDE_EFFECT:g} point"
        + (f"; failing: {', '.join(failed)}" if failed else "")
    )
    return CheckResult("Injection", not failed, summary, rows=rows)


def _by_tablet(verdict, tablet: str) -> list:
    return [v for v in verdict.violations if not v.suppressed and tablet_of(v.commandment).name == tablet]


def idioms(fixtures: Path = IDIOMS) -> CheckResult:
    """The idioms of the common frameworks (a Django model with ``Meta``, a
    FastAPI router, a click group, an exception hierarchy...) are how good
    code in those frameworks is written: ModuleDesign must find nothing in
    any of them. Clarity's count is shown for information."""
    files = sorted(fixtures.glob("*.py"))
    if not files:
        return CheckResult("Idioms", False, "no idiom fixtures")
    rows, flagged = [], []
    for path in files:
        verdict = run(path)
        found = _by_tablet(verdict, "ModuleDesign")
        if found:
            flagged.append(path.name)
        rows.append(
            (
                path.name,
                "; ".join(f"#{v.commandment} {v.reason} at line {v.line} ({v.symbol})" for v in found)
                or "no ModuleDesign Violation",
                f"Clarity Violations: {len(_by_tablet(verdict, 'Clarity'))}",
            )
        )
    summary = (
        f"{len(files) - len(flagged)} of {len(files)} idiom fixtures have no ModuleDesign Violation"
        + (f"; flagged: {', '.join(flagged)}" if flagged else "")
    )
    return CheckResult("Idioms", not flagged, summary, rows=rows)


ALL_CHECKS = (beats_size, helper_split, reformat_invariance, injection, idioms, spread, convergent)
# The criteria --gate holds: each passes on the full Benchmark. Beats size is
# not among them: on the corpus it cannot yet tell the Score from size.
GATED = (helper_split, reformat_invariance, injection, idioms, spread, convergent)


def _table_row(cells: Iterable[str]) -> str:
    return "| " + " | ".join(cell.replace("|", "\\|") for cell in cells) + " |"


def crashed(check, error: Exception) -> CheckResult:
    """A check that raised has not passed; the other checks still report."""
    name = check.__name__.replace("_", " ").capitalize()
    return CheckResult(name, False, f"the check raised {type(error).__name__}: {error}")


def run_checks(checks=None) -> list[CheckResult]:
    results = []
    for check in checks or ALL_CHECKS:
        try:
            result = check()
        except Exception as error:  # noqa: BLE001 - whatever it is, report it
            result = crashed(check, error)
        results.append(replace(result, gated=check in GATED))
    return results


def gate_failures(results: list[CheckResult]) -> list[CheckResult]:
    """The gated criteria that did not pass. One that could not decide
    fails too: a gate that lets through what it could not check guards
    nothing."""
    return [r for r in results if r.gated and r.passed is not True]


def render_report(results: list[CheckResult]) -> str:
    lines = [
        "# ValiditySuite report",
        "",
        "Generated by `python -m evals.validity`. PASS and FAIL are criteria the data",
        "can decide; REPORTED ones cannot be decided yet and are shown for the record.",
        "`python -m evals.validity --gate` fails unless every gated criterion passes; gated: "
        + (", ".join(r.name for r in results if r.gated) or "none")
        + ".",
        "",
        "| Criterion | Status | Summary |",
        "|---|---|---|",
    ]
    lines += [_table_row((r.name, r.status, r.summary)) for r in results]
    for r in results:
        if r.rows:
            # Markdown only draws a table under a header row and a delimiter row.
            width = max(len(row) for row in r.rows)
            lines += ["", f"## {r.name}", "", "|" + "  |" * width, "|" + "---|" * width]
            lines += [_table_row(row) for row in r.rows]
    return "\n".join(lines) + "\n"
