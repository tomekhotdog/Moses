"""Tablets: groups of Commandments scored once, by FlaggedShare.

A Tablet's metric is the share of its population covered by the union of its
Commandments' unsuppressed Spans, so a statement flagged by three Commandments
is charged once. The strict score of a Tablet is the same measure with its
suppressed Spans counted.
"""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections import defaultdict
from dataclasses import dataclass, replace
from typing import Iterable, Iterator, Sequence

from .commandments import ALL_COMMANDMENTS
from .commandments._ast_helpers import statement_columns, statement_lines
from .commandments._complexity import function_masses
from .models import Codebase, FunctionMass, SourceFile, TabletResult, Violation, fingerprinted
from .normalisation import load_benchmark, score_from_share
from .suppressions import Suppressions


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
COMMANDMENT_NUMBERS = frozenset(_TABLET_BY_COMMANDMENT)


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
    total = flagged = 0
    for _file, hit, count in _flagged_statements(violations, population):
        flagged += hit
        total += count
    return flagged / total if total else None


def _flagged_statements(
    violations: Iterable[Violation], population: Sequence[SourceFile]
) -> Iterator[tuple[str, int, int]]:
    """(file, flagged statements, statements) for every file of
    ``population``, counted as ``statement_share`` says."""
    spans = _spans_by_file(violations)
    for f in population:
        statements = statement_lines(f)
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
        yield f.relpath, len(touched) + len(comments), len(statements) + len(comments)


def mass_share(violations: Iterable[Violation], masses: Sequence[FunctionMass]) -> float | None:
    """Mass of the flagged functions over the mass of all functions; ``None``
    when there is no mass to share.

    A function is flagged through its ``def`` line, so a Violation meant to
    flag a function must span it whole, not only the offending lines inside.
    """
    total = sum(m.mass for m in masses)
    if total == 0:
        return None
    flagged = sum(m.mass for m in _flagged_masses(violations, masses))
    return flagged / total


def _flagged_masses(violations: Iterable[Violation], masses: Sequence[FunctionMass]) -> list[FunctionMass]:
    spans = _spans_by_file(violations)
    return [
        m
        for m in masses
        if any(start <= line <= end for start, end, _column in spans.get(m.file, ()) for line in m.lines)
    ]


def _measure_tablet(
    tablet: Tablet, violations: list[Violation], population: Codebase, masses
) -> tuple[float | None, dict[str, float], dict | None]:
    """The Tablet's FlaggedShare, as ``_share`` computes it; each file's part
    of it (the parts sum to the share): what that file's flagged statements,
    or flagged mass, weigh in the whole; and the population the share
    divides (unit, size, flagged)."""
    parts: dict[str, float] = defaultdict(float)
    if tablet.by_mass:
        total = sum(m.mass for m in masses)
        if total == 0:
            return None, {}, None
        flagged_masses = _flagged_masses(violations, masses)
        for m in flagged_masses:
            parts[m.file] += m.mass / total
        flagged = sum(m.mass for m in flagged_masses)
        counted = {"unit": "mass", "size": round(total, 2), "flagged": round(flagged, 2)}
        return flagged / total, dict(parts), counted
    counts = list(_flagged_statements(violations, population.files))
    total = sum(count for _file, _hit, count in counts)
    if not total:
        return None, {}, None
    for file, hit, _count in counts:
        if hit:
            parts[file] += hit / total
    flagged = sum(hit for _file, hit, _count in counts)
    return flagged / total, dict(parts), {"unit": "statements", "size": total, "flagged": flagged}


def _run_detector(commandment, view: Codebase, config) -> tuple[str, list[Violation], str]:
    """(status, Violations, error text) for one Commandment."""
    rule_config = config.commandments.config_for(commandment.number)
    if rule_config is None:
        rule_config = commandment.RuleConfig()
    try:
        found = commandment.detect(view, rule_config)
    except Exception as exc:  # noqa: BLE001 - one bad rule must not crash the run
        return "error", [], f"{type(exc).__name__}: {exc}"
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


def judge_tablets(
    codebase: Codebase, config, suppressions: Suppressions | None = None
) -> tuple[list[TabletResult], list[Violation]]:
    """Run every enabled Commandment and score its Tablet.

    Source Tablets see the Codebase without its test files; the Tests Tablet
    sees all of it, and like every Tablet is shared over the source. A Tablet
    with no enabled Commandment is omitted. A Commandment that raises is
    reported on its row and left out of the share; a Tablet none of whose
    Commandments could run is itself an ``error``.

    Violations that ``suppressions`` (by default, the Codebase's own) cover
    are marked suppressed: they stay in the Verdict and in each Tablet's
    ``strict_score``, and leave every share and score.
    """
    if suppressions is None:
        suppressions = Suppressions.read(codebase.files, COMMANDMENT_NUMBERS)
    benchmark = load_benchmark()
    source = codebase.without_tests()
    by_number = {c.number: c for c in ALL_COMMANDMENTS}
    results: list[TabletResult] = []
    violations: list[Violation] = []
    for tablet in TABLETS:
        view = codebase if tablet.name == "Tests" else source
        masses = function_masses(view) if tablet.by_mass else None
        rows: list[dict] = []
        found_here: list[Violation] = []
        for number in tablet.commandments:
            commandment = by_number.get(number)
            if commandment is None or not config.is_enabled(number):
                continue
            status, found, error = _run_detector(commandment, view, config)
            found = suppressions.applied(found)
            share = _share(tablet, found, source, masses) if status == "measured" else None
            row = {
                "number": number,
                "name": commandment.name,
                "status": status,
                "flagged_share": None if share is None else round(share, 4),
                "score": None
                if share is None
                else round(score_from_share(share, benchmark.commandment(number)), 2),
                "violation_count": len(found),
                "suppressed_count": sum(1 for v in found if v.suppressed),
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
            share, parts, counted = _measure_tablet(tablet, found_here, source, masses)
            if share is not None:
                result.status = "measured"
                result.flagged_share = share
                result.score = score_from_share(share, benchmark.tablet(tablet.name))
                result.file_shares = parts
                result.population = counted
                result.strict_score = result.score
                if any(v.suppressed for v in found_here):
                    counted_all = [replace(v, suppressed=False) for v in found_here]
                    strict, _parts, _counted = _measure_tablet(tablet, counted_all, source, masses)
                    result.strict_score = score_from_share(strict, benchmark.tablet(tablet.name))
        results.append(result)
        violations.extend(found_here)
    return results, fingerprinted(violations)
