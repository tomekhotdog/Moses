"""Tablets: groups of Commandments scored once, by FlaggedShare.

A Tablet's metric is the share of its population covered by the union of its
Commandments' unsuppressed Spans, so a statement flagged by three Commandments
is charged once.
"""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections import defaultdict
from dataclasses import dataclass
from typing import Iterable, Sequence

from .commandments import ALL_COMMANDMENTS, PREVIEW_COMMANDMENTS
from .commandments._ast_helpers import statement_columns, statement_lines
from .commandments._complexity import function_masses
from .commandments.base import UNMIGRATED
from .models import Codebase, FunctionMass, SourceFile, TabletResult, Violation, fingerprinted
from .normalisation import load_benchmark, score_from_share


@dataclass(frozen=True)
class Tablet:
    name: str
    commandments: tuple[int, ...]
    by_mass: bool = False  # population is functions weighted by mass, not lines


TABLETS: tuple[Tablet, ...] = (
    Tablet("Complexity", (11, 12, 13, 14, 31), by_mass=True),
    Tablet("Duplication", (3, 4, 16, 17)),
    Tablet("ErrorHandling", (6, 18, 32)),
    Tablet("ModuleDesign", (1, 2, 8, 21, 22, 28, 29, 30)),
    Tablet("Clarity", (5, 9, 10, 15, 23, 24, 25, 27)),
    Tablet("Hygiene", (7, 33, 34)),
    Tablet("Tests", (19, 20, 26)),
)

_TABLET_BY_COMMANDMENT = {n: tablet for tablet in TABLETS for n in tablet.commandments}


def tablet_of(number: int) -> Tablet:
    return _TABLET_BY_COMMANDMENT[number]


def _spans_by_file(violations: Iterable[Violation]) -> dict[str, list[tuple[int, int, int | None]]]:
    spans: dict[str, list[tuple[int, int, int | None]]] = defaultdict(list)
    for v in violations:
        if not v.suppressed:
            spans[v.file].append((v.line, v.end_line, v.column))
    return spans


def _comment_lines(source: SourceFile, spans: list[tuple[int, int]]) -> set[int]:
    """The own-line comments of ``source`` that lie inside any of ``spans``."""
    lines = source.comment_lines
    return {
        line
        for start, end in spans
        for line in lines[bisect_left(lines, start) : bisect_right(lines, end)]
    }


def statement_share(
    violations: Iterable[Violation], population: Sequence[SourceFile]
) -> float | None:
    """Flagged statements over all statements of ``population``; ``None`` when
    there is nothing to count.

    A Span flags every statement it touches. A Span that touches none lies in
    comments, and is charged one statement for each comment line it covers
    that no other Span has already paid for: a comment that earns its place
    weighs nothing, one that is flagged weighs what a statement does. Counting
    statements, not lines, is what keeps the share still when code is
    re-wrapped, spaced out or commented.

    A Span with a column names one statement, the one beginning there, and
    flags it alone: lines cannot tell apart statements that share one.
    """
    spans = _spans_by_file(violations)
    total = flagged = 0
    for f in population:
        statements = statement_lines(f)
        total += len(statements)
        firsts = [first for first, _last in statements]
        lasts = [last for _first, last in statements]
        columns = statement_columns(f)
        touched: set[int] = set()
        on_code: list[tuple[int, int]] = []
        on_comments: list[tuple[int, int]] = []
        for start, end, column in spans.get(f.relpath, ()):
            if column is not None:
                named = [
                    index
                    for index in range(bisect_left(firsts, start), bisect_right(firsts, start))
                    if columns[index] == column
                ]
                if named:
                    touched.add(named[0])
                    on_code.append((start, end))
                    continue
            index = at = bisect_left(lasts, start)
            while index < len(statements) and statements[index][0] <= end:
                touched.add(index)
                index += 1
            (on_code if index > at else on_comments).append((start, end))
        comments = _comment_lines(f, on_comments) - _comment_lines(f, on_code)
        flagged += len(touched) + len(comments)
        total += len(comments)
    return flagged / total if total else None


def mass_share(violations: Iterable[Violation], masses: Sequence[FunctionMass]) -> float | None:
    """Mass of the flagged functions over the mass of all functions; ``None``
    when there is no mass to share.

    A function is flagged through its ``def`` line, so a Violation meant to
    flag a function must span it whole, not only the offending lines inside.
    """
    total = sum(m.mass for m in masses)
    if total == 0:
        return None
    spans = _spans_by_file(violations)
    flagged = sum(
        m.mass
        for m in masses
        if any(start <= line <= end for start, end, _column in spans.get(m.file, ()) for line in m.lines)
    )
    return flagged / total


def _run_detector(commandment, view: Codebase, config) -> tuple[str, list[Violation], str]:
    """(status, Violations, error text) for one Commandment."""
    rule_config = config.commandments.config_for(commandment.number)
    if rule_config is None:
        rule_config = commandment.RuleConfig()
    try:
        found = commandment.detect(view, rule_config)
    except Exception as exc:  # noqa: BLE001 - one bad rule must not crash the run
        return "error", [], f"{type(exc).__name__}: {exc}"
    if found is UNMIGRATED:
        return "unmigrated", [], ""
    if found is None:
        return "not_measured", [], ""
    return "measured", list(found), ""


def _share(tablet: Tablet, violations: list[Violation], population: Codebase, masses) -> float | None:
    """Every Tablet's population is the source code, the Tests Tablet's too:
    it asks how much of the source no asserting test speaks for, so writing
    more tests of what is tested cannot make the untested weigh less.
    Violations in test files (a test that asserts nothing) are reported and
    weigh nothing."""
    if tablet.by_mass:
        return mass_share(violations, masses)
    return statement_share(violations, population.files)


def judge_tablets(codebase: Codebase, config) -> tuple[list[TabletResult], list[Violation]]:
    """Run every migrated, enabled Commandment and score its Tablet.

    Source Tablets see the Codebase without its test files; the Tests Tablet
    sees all of it, and like every Tablet is shared over the source. A Tablet with no migrated Commandment is omitted. A
    Commandment that raises is reported on its row and left out of the share;
    a Tablet none of whose Commandments could run is itself an ``error``.
    """
    benchmark = load_benchmark()
    source = codebase.without_tests()
    by_number = {c.number: c for c in (*ALL_COMMANDMENTS, *PREVIEW_COMMANDMENTS)}
    results: list[TabletResult] = []
    violations: list[Violation] = []
    for tablet in TABLETS:
        view = codebase if tablet.name == "Tests" else source
        masses = function_masses(view) if tablet.by_mass else None
        rows: list[dict] = []
        found_here: list[Violation] = []
        for number in tablet.commandments:
            commandment = by_number.get(number)
            if commandment is None or not config.detects(number):
                continue
            status, found, error = _run_detector(commandment, view, config)
            if status == "unmigrated":
                continue
            share = _share(tablet, found, source, masses) if status == "measured" else None
            row = {
                "number": number,
                "status": status,
                "flagged_share": None if share is None else round(share, 4),
                "score": None
                if share is None
                else round(score_from_share(share, benchmark.commandment(number)), 2),
                "violation_count": len(found),
            }
            if error:
                row["error"] = error
            rows.append(row)
            found_here.extend(found)
        if not rows:
            continue
        result = TabletResult(name=tablet.name, commandments=rows)
        statuses = {row["status"] for row in rows}
        if "measured" not in statuses and "error" in statuses:
            result.status = "error"
        if "measured" in statuses:
            share = _share(tablet, found_here, source, masses)
            if share is not None:
                result.status = "measured"
                result.flagged_share = share
                result.score = score_from_share(share, benchmark.tablet(tablet.name))
        results.append(result)
        violations.extend(found_here)
    return results, fingerprinted(violations)
