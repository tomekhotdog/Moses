"""Commandment 12 — Low cognitive complexity.

Judges each FoldedFunction: a top-level function or method together with the
private helpers used only on its behalf, their cognitive complexity
(SonarSource definition) and cyclomatic complexity counting as its own, so
splitting a function up does not make it look simpler. Closures count toward
the function that holds them. See ``_complexity`` for both measures.

When max(cognitive, cyclomatic) is at or above ``violation_threshold``:

- ``over_budget``: the function itself, its Span the whole function, detail
  ``cognitive``, ``cyclomatic`` and ``folded_helpers``;
- ``folded_into_over_budget``: each helper folded into it, its Span the
  whole helper, detail ``folded_into``,

so the whole of an over-budget function is flagged however it was split.
``None`` when the Codebase has no function.
"""

from __future__ import annotations

from dataclasses import dataclass


from ..models import Violation
from ._ast_helpers import parse_file
from ._complexity import FoldedFunction, folded_functions
from .base import Commandment

NUMBER = 12
NAME = "Low cognitive complexity"


@dataclass(frozen=True)
class RuleConfig:
    # Budget from the 80-repository Benchmark (2026-12-11): statement-weighted
    # 80th percentile of the pooled units, 28 for the folded function's
    # max(cognitive, cyclomatic) (p70 16, p90 55); flagged at or above.
    violation_threshold: int = 30


class LowCognitiveComplexity(Commandment):
    number = NUMBER
    name = NAME
    RuleConfig = RuleConfig

    def detect(self, codebase, config: RuleConfig) -> list[Violation] | None:
        found: list[Violation] = []
        measured = False
        for source in codebase.files:
            tree = parse_file(source)
            if tree is None:
                continue
            for function in folded_functions(tree):
                measured = True
                if max(function.cognitive, function.cyclomatic) >= config.violation_threshold:
                    found.extend(_violations(function, source.relpath))
        return found if measured else None


def _violations(function: FoldedFunction, relpath: str) -> list[Violation]:
    """One Violation for the function and one for each helper folded into it,
    so the whole of an over-budget function is flagged however it was split."""
    (_name, root), *helpers = function.members
    found = [
        Violation(
            commandment=NUMBER,
            reason="over_budget",
            file=relpath,
            line=root.lineno,
            end_line=root.end_lineno or root.lineno,
            symbol=function.qualname,
            detail={
                "cognitive": function.cognitive,
                "cyclomatic": function.cyclomatic,
                "folded_helpers": len(helpers),
            },
        )
    ]
    found.extend(
        Violation(
            commandment=NUMBER,
            reason="folded_into_over_budget",
            file=relpath,
            line=helper.lineno,
            end_line=helper.end_lineno or helper.lineno,
            symbol=name,
            detail={"folded_into": function.qualname},
        )
        for name, helper in helpers
    )
    return found
