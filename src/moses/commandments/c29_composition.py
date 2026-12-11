"""Commandment 29 — Composition over inheritance.

Metric: mean inheritance depth, excluding stdlib/third-party bases (any base
whose name isn't defined in this codebase). Curve: 100 − 50·max(0, M − 1).

Score v3 (``detect``) flags the class instead of averaging: ``deep_inheritance``
for a class more than ``budget`` layers of in-Codebase classes below the top
of its hierarchy, with the count as ``depth``. The Span is the header of the
``class`` statement (from its first decorator to the colon before the body):
the base it names is the evidence; spanning the body made the share measure
the size of a few deep classes.
Against ``evaluate``:

- a base is the class its module and name say it is (``ClassIndex``).
  ``evaluate`` keys classes by bare name, so of two classes called ``Base``
  the one defined last stood in for both, and a framework's ``View`` counted
  as ours when we had a ``View`` anywhere;
- exception classes are not judged: an exception hierarchy is deep on
  purpose, so that a caller can catch as broadly or as narrowly as it needs;
- nested classes are not judged (``Meta``, ``Options``).

``None`` when no class is judged.
"""

from __future__ import annotations

import ast
from dataclasses import dataclass

from ..models import CommandmentResult, Violation
from ._ast_helpers import clamp, class_header_span, iter_classes, mean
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
    slope: float = 50.0


def _base_names(cls: ast.ClassDef) -> list[str]:
    names = []
    for base in cls.bases:
        if isinstance(base, ast.Name):
            names.append(base.id)
        elif isinstance(base, ast.Attribute):
            names.append(base.attr)
    return names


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

    def evaluate(self, codebase, config: RuleConfig) -> CommandmentResult:
        classes: dict[str, ast.ClassDef] = {}
        located: dict[str, str] = {}
        for source, cls in iter_classes(codebase):
            classes[cls.name] = cls
            located[cls.name] = source.relpath

        if not classes:
            return self.not_measured()

        depth_cache: dict[str, int] = {}

        def depth(name: str, seen: frozenset[str]) -> int:
            if name in depth_cache:
                return depth_cache[name]
            if name not in classes or name in seen:
                return 0
            cls = classes[name]
            local_bases = [b for b in _base_names(cls) if b in classes]
            if not local_bases:
                depth_cache[name] = 0
                return 0
            best = 1 + max(depth(b, seen | {name}) for b in local_bases)
            depth_cache[name] = best
            return best

        values = []
        violations = []
        for name, cls in classes.items():
            d = depth(name, frozenset())
            values.append(d)
            if d > 1:
                violations.append(
                    {
                        "file": located[name],
                        "line": cls.lineno,
                        "function": name,
                        "depth": d,
                    }
                )

        m = mean(values)
        score = clamp(100 - config.slope * max(0, m - config.budget))
        violations.sort(key=lambda v: v["depth"], reverse=True)

        return CommandmentResult(
            number=NUMBER,
            name=NAME,
            metric=round(m, 2),
            score_contribution=score,
            status="measured",
            detail={"mean_depth": round(m, 2), "class_count": len(values)},
            violations=violations[:50],
        )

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
