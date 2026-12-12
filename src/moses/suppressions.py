"""Suppressions: ``# moses: ignore[CNN]`` comments, read once per Codebase.

A Suppression names the Commandments it excuses (``# moses: ignore[C30]``,
several as ``[C30, C2]``) and applies to a Violation of one of them whose
Span begins on the comment's line, or on the line below when the comment is
alone on its line. A comment alone on the line above a decorated ``def`` or
``class`` also reaches past the decorators to the ``def`` or ``class``
line, where a Span of the definition begins. It is read from the token
stream, so a ``#`` inside a string is not one.

A comment that names no Commandment (``# moses: ignore``), or names one
Moses does not have, is an error: it suppresses nothing and is reported. A
Suppression that excuses nothing is reported as stale, naming each of its
Commandments that ran and found nothing there.
"""

from __future__ import annotations

import ast
import re
from collections import defaultdict
from dataclasses import dataclass, replace
from functools import cached_property
from typing import Collection, Iterable

from .code_index import code_index
from .models import SourceFile, Violation

_DIRECTIVE = re.compile(r"#\s*moses:\s*ignore\b(?P<named>\[[^\]]*\])?")
_NUMBER = re.compile(r"C(\d+)")


@dataclass(frozen=True)
class Suppression:
    """One valid ``# moses: ignore[...]`` comment."""

    file: str
    line: int
    commandments: frozenset[int]
    # the lines a Violation's Span may begin on to be covered: the comment's
    # own, and when it is alone on its line, the next and past decorators
    reaches: frozenset[int]

    def covers(self, violation: Violation) -> bool:
        return (
            violation.commandment in self.commandments
            and violation.file == self.file
            and violation.line in self.reaches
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
            decorated: dict[int, int] | None = None
            for comment in source.comments:
                found = _DIRECTIVE.search(comment.text)
                if found is None:
                    continue
                numbers, reason = _named(found.group("named"), known)
                if reason:
                    errors.append(
                        {"file": source.relpath, "line": comment.line, "text": comment.text, "reason": reason}
                    )
                    continue
                reaches = {comment.line}
                if comment.own_line:
                    if decorated is None:
                        decorated = _decorated(source)
                    below = comment.line + 1
                    reaches |= {below, decorated.get(below, below)}
                valid.append(Suppression(source.relpath, comment.line, numbers, frozenset(reaches)))
        return cls(tuple(valid), tuple(errors))

    @cached_property
    def _by_line(self) -> dict[tuple[str, int], list[Suppression]]:
        """The Suppressions that may cover a Violation beginning at (file, line)."""
        by_line: dict[tuple[str, int], list[Suppression]] = defaultdict(list)
        for suppression in self.valid:
            for line in suppression.reaches:
                by_line[suppression.file, line].append(suppression)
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


def _decorated(source: SourceFile) -> dict[int, int]:
    """The line of each decorated ``def`` and ``class`` of ``source``, by the
    line of its first decorator."""
    return {
        min(decorator.lineno for decorator in node.decorator_list): node.lineno
        for node in code_index(source).of_type(ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
        if node.decorator_list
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
