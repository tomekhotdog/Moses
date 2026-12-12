"""Suppressions: ``# moses: ignore[CNN]`` comments, read once per Codebase.

A Suppression names the Commandments it excuses (``# moses: ignore[C30]``,
several as ``[C30, C2]``) and applies to a Violation of one of them whose
Span begins on the comment's line, or on the line below when the comment is
alone on its line. It is read from the token stream, so a ``#`` inside a
string is not one.

A comment that names no Commandment (``# moses: ignore``), or names one
Moses does not have, is an error: it suppresses nothing and is reported. A
Suppression that excuses nothing is reported as stale, naming each of its
Commandments that ran and found nothing there.
"""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass, replace
from functools import cached_property
from typing import Collection, Iterable

from .models import SourceFile, Violation

_DIRECTIVE = re.compile(r"#\s*moses:\s*ignore\b(?P<named>\[[^\]]*\])?")
_NUMBER = re.compile(r"C(\d+)")


@dataclass(frozen=True)
class Suppression:
    """One valid ``# moses: ignore[...]`` comment."""

    file: str
    line: int
    own_line: bool  # alone on its line: it also speaks for the line below
    commandments: frozenset[int]

    def covers(self, violation: Violation) -> bool:
        return (
            violation.commandment in self.commandments
            and violation.file == self.file
            and (violation.line == self.line or (self.own_line and violation.line == self.line + 1))
        )


@dataclass(frozen=True)
class Suppressions:
    """The Suppressions of a Codebase, and the comments that tried to be one
    and could not (``errors``: file, line, text, reason)."""

    valid: tuple[Suppression, ...] = ()
    errors: tuple[dict, ...] = ()

    @classmethod
    def read(cls, files: Iterable[SourceFile], known: Collection[int]) -> "Suppressions":
        """Every Suppression in ``files``; ``known`` are the Commandment
        numbers a Suppression may name."""
        valid: list[Suppression] = []
        errors: list[dict] = []
        for source in files:
            for comment in source.comments:
                found = _DIRECTIVE.search(comment.text)
                if found is None:
                    continue
                numbers, reason = _named(found.group("named"), known)
                if reason:
                    errors.append(
                        {"file": source.relpath, "line": comment.line, "text": comment.text, "reason": reason}
                    )
                else:
                    valid.append(Suppression(source.relpath, comment.line, comment.own_line, numbers))
        return cls(tuple(valid), tuple(errors))

    @cached_property
    def _by_line(self) -> dict[tuple[str, int], list[Suppression]]:
        """The Suppressions that may cover a Violation beginning at (file, line)."""
        by_line: dict[tuple[str, int], list[Suppression]] = defaultdict(list)
        for suppression in self.valid:
            by_line[suppression.file, suppression.line].append(suppression)
            if suppression.own_line:
                by_line[suppression.file, suppression.line + 1].append(suppression)
        return dict(by_line)

    def applied(self, violations: Iterable[Violation]) -> list[Violation]:
        """``violations``, each marked suppressed when a Suppression covers it."""
        return [replace(v, suppressed=True) if self._covered(v) else v for v in violations]

    def _covered(self, violation: Violation) -> bool:
        return any(s.covers(violation) for s in self._by_line.get((violation.file, violation.line), ()))

    def report(self, violations: Iterable[Violation], ran: Collection[int]) -> dict:
        """The Verdict's ``suppressions`` section: the errors, the stale
        Suppressions, and ``count``, the Violations suppressed. A Suppression
        is stale for each Commandment it names that ran (``ran``) and has no
        Violation it covers; one naming a Commandment that did not run
        (disabled, not measured, raised) cannot be told stale."""
        violations = list(violations)
        used: set[tuple[str, int, int]] = set()
        for v in violations:
            for s in self._by_line.get((v.file, v.line), ()):
                if s.covers(v):
                    used.add((s.file, s.line, v.commandment))
        stale = []
        for s in self.valid:
            idle = sorted(n for n in s.commandments if n in ran and (s.file, s.line, n) not in used)
            if idle:
                stale.append({"file": s.file, "line": s.line, "commandments": idle})
        return {
            "errors": list(self.errors),
            "stale": stale,
            "count": sum(1 for v in violations if v.suppressed),
        }


def _named(named: str | None, known: Collection[int]) -> tuple[frozenset[int], str]:
    """The Commandment numbers between the brackets, and the reason they
    cannot be honoured ("" when they can)."""
    if named is None or not named[1:-1].strip():
        return frozenset(), "names no Commandment: write # moses: ignore[CNN]"
    numbers = set()
    for part in named[1:-1].split(","):
        part = part.strip()
        number = _NUMBER.fullmatch(part)
        if number is None:
            return frozenset(), f"{part!r} is not a Commandment: write CNN, e.g. C25"
        if int(number.group(1)) not in known:
            return frozenset(), f"no Commandment {part}"
        numbers.add(int(number.group(1)))
    return frozenset(numbers), ""
