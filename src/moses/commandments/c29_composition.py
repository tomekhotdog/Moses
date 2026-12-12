"""Commandment 29 — Composition over inheritance.

Flags a class more than ``budget`` layers of in-Codebase classes below the
top of its hierarchy, reason ``deep_inheritance``, with the count as
``depth``. The Span is the header of the ``class`` statement (from its first
decorator to the colon before the body): the base it names is the evidence;
spanning the body made the share measure the size of a few deep classes.
The symbol is the class's qualified name.

- a base is the class its module and name say it is (``ClassIndex``): of
  two classes called ``Base`` each is itself, and a framework's ``View`` is
  not ours because we have a ``View`` somewhere; bases from outside the
  Codebase add no depth;
- exception classes (a class that, or whose ancestor, inherits from an
  outside class named ``…Error``, ``…Exception`` or ``…Warning``) are not
  judged: an exception hierarchy is deep on purpose, so that a caller can
  catch as broadly or as narrowly as it needs;
- nested classes are not judged (``Meta``, ``Options``).

``None`` when no class is judged.
"""

from __future__ import annotations

from dataclasses import dataclass

from ..models import Violation
from ._ast_helpers import class_header_span
from ._class_index import ClassIndex, ClassKey
from .base import Commandment

NUMBER = 29
NAME = "Composition over inheritance"


@dataclass(frozen=True)
class RuleConfig:
    # Budget from the 80-repository Benchmark (2026-12-11): statement-weighted
    # 80th percentile of the pooled units, 2 (p70 1, p90 2): inheritance
    # depth above it is flagged.
    budget: float = 2.0


def _depths(index: ClassIndex) -> dict[ClassKey, int]:
    """For each class, the number of in-Codebase classes on its longest way
    up. Classes that name each other as bases are cut where the walk meets
    them again."""
    depth: dict[ClassKey, int] = {}
    for entry in index.classes:
        stack = [entry.key]
        while stack:
            key = stack[-1]
            if key in depth:
                stack.pop()
                continue
            waiting = [base for base in index.bases(key) if base not in depth and base not in stack]
            if waiting:
                stack.extend(dict.fromkeys(waiting))
                continue
            depth[key] = max((depth[base] + 1 for base in index.bases(key) if base in depth), default=0)
            stack.pop()
    return depth


_EXCEPTION_ENDINGS = ("Error", "Exception", "Warning")


def _is_exception(index: ClassIndex, key: ClassKey) -> bool:
    """Whether ``key`` or a class above it inherits from an exception class
    from outside the Codebase."""
    return any(
        base.rpartition(".")[2].endswith(_EXCEPTION_ENDINGS)
        for above in (key, *index.ancestors(key))
        for base in index.external_bases(above)
    )


class Composition(Commandment):
    number = NUMBER
    name = NAME
    RuleConfig = RuleConfig

    def detect(self, codebase, config: RuleConfig) -> list[Violation] | None:
        index = ClassIndex.of(codebase)
        depth = _depths(index)
        found = []
        judged = False
        for entry in index.classes:
            if entry.nested or _is_exception(index, entry.key):
                continue
            judged = True
            if depth[entry.key] > config.budget:
                line, end_line = class_header_span(entry.node, entry.source)
                found.append(
                    Violation(
                        commandment=NUMBER,
                        reason="deep_inheritance",
                        file=entry.source.relpath,
                        line=line,
                        end_line=end_line,
                        symbol=entry.key[1],
                        detail={"depth": depth[entry.key]},
                    )
                )
        return sorted(found, key=lambda v: (v.file, v.line)) if judged else None
