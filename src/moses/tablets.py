"""Tablets: groups of Commandments scored once, by FlaggedShare.

A Tablet's metric is the share of its population covered by the union of its
Commandments' unsuppressed Spans, so a line flagged by three Commandments is
charged once.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from typing import Iterable, Sequence

from .models import SourceFile, Unit, Violation


@dataclass(frozen=True)
class Tablet:
    name: str
    commandments: tuple[int, ...]
    by_mass: bool = False  # population is function Units weighted by mass, not lines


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


def _spans_by_file(violations: Iterable[Violation]) -> dict[str, list[tuple[int, int]]]:
    spans: dict[str, list[tuple[int, int]]] = defaultdict(list)
    for v in violations:
        if not v.suppressed:
            spans[v.file].append((v.line, v.end_line))
    return spans


def line_share(violations: Iterable[Violation], population: Sequence[SourceFile]) -> float | None:
    """Flagged non-blank lines over all non-blank lines of ``population``;
    ``None`` when the population is empty."""
    total = sum(len(f.non_blank_lines) for f in population)
    if total == 0:
        return None
    spans = _spans_by_file(violations)
    flagged = 0
    for f in population:
        covered: set[int] = set()
        for start, end in spans.get(f.relpath, ()):
            covered.update(range(start, end + 1))
        flagged += len(covered & f.non_blank_lines)
    return flagged / total


def mass_share(violations: Iterable[Violation], units: Sequence[Unit]) -> float | None:
    """Mass of flagged Units over the mass of all Units; ``None`` when there is
    no mass to share."""
    total = sum(u.mass for u in units)
    if total == 0:
        return None
    spans = _spans_by_file(violations)
    flagged = sum(
        u.mass
        for u in units
        if any(start <= line <= end for start, end in spans.get(u.file, ()) for line in u.lines)
    )
    return flagged / total
