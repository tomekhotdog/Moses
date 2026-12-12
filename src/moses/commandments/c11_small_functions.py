"""Commandment 11 — Small functions.

Flags a function or method (closures included, each judged on its own) whose
size in statements — its ``def`` and every statement under it, closures
included, docstrings aside — is over ``statement_budget``; reason
``over_length``, detail ``statements``. Statements, not lines, so re-wrapping
or commenting a function does not change its size. The Span is the whole
function, so the Complexity Tablet charges its FunctionMass. ``None`` when
the Codebase has no function.
"""

from __future__ import annotations

from dataclasses import dataclass

from ..models import Violation
from ._ast_helpers import iter_functions
from ._complexity import statements
from .base import Commandment

NUMBER = 11
NAME = "Small functions"


@dataclass(frozen=True)
class RuleConfig:
    # Statements above which a function is flagged (statements, not
    # lines: fastapi has 77 functions over 50 lines that are under 15
    # statements).
    # Budget from the 80-repository Benchmark (2026-12-11): statement-weighted
    # 80th percentile of the pooled units, 31 (p70 23, p90 50).
    statement_budget: int = 30


class SmallFunctions(Commandment):
    number = NUMBER
    name = NAME
    RuleConfig = RuleConfig

    def detect(self, codebase, config: RuleConfig) -> list[Violation] | None:
        funcs = list(iter_functions(codebase))
        if not funcs:
            return None
        return [
            Violation(
                commandment=NUMBER,
                reason="over_length",
                file=f.file.relpath,
                line=f.lineno,
                end_line=f.node.end_lineno or f.lineno,
                symbol=f.qualname or f.name,
                detail={"statements": size},
            )
            for f in funcs
            if (size := statements(f.node)) > config.statement_budget
        ]
