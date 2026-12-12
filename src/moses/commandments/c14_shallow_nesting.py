"""Commandment 14 — Shallow nesting.

Flags a function or method whose deepest nesting of control structures
(``if``, ``for``, ``while``, ``try``, ``with``, ``match`` and their async and
``except*`` forms; closures included; an ``if``/``elif`` chain is one level)
is ``violation_threshold`` or more; reason ``too_deep``, detail ``depth``.
The Span is the whole function, so the Complexity Tablet charges its
FunctionMass. ``None`` when the Codebase has no function.
"""

from __future__ import annotations

from dataclasses import dataclass

from ..models import Violation
from ._ast_helpers import iter_functions
from ._complexity import nesting_depth
from .base import Commandment

NUMBER = 14
NAME = "Shallow nesting"


@dataclass(frozen=True)
class RuleConfig:
    # Budget from the 80-repository Benchmark (2026-12-11): statement-weighted
    # 80th percentile of the pooled units, 3 (p70 2, p90 4); flagged at or
    # above 4, the first Budget that leaves 80% of statements unflagged.
    violation_threshold: int = 4


class ShallowNesting(Commandment):
    number = NUMBER
    name = NAME
    RuleConfig = RuleConfig

    def detect(self, codebase, config: RuleConfig) -> list[Violation] | None:
        funcs = list(iter_functions(codebase))
        if not funcs:
            return None
        found = []
        for f in funcs:
            depth = nesting_depth(f.node)
            if depth >= config.violation_threshold:
                found.append(
                    Violation(
                        commandment=NUMBER,
                        reason="too_deep",
                        file=f.file.relpath,
                        line=f.lineno,
                        end_line=f.node.end_lineno or f.lineno,
                        symbol=f.qualname or f.name,
                        detail={"depth": depth},
                    )
                )
        return found
