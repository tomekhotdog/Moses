"""Commandment 11 — Small functions.

Metric: p95 of non-blank LOC per function.
Curve:  100 − 2·max(0, p95 − 50).
"""

from __future__ import annotations

from dataclasses import dataclass

from ..models import CommandmentResult, Violation
from ._ast_helpers import clamp, iter_functions, percentile
from ._complexity import statements
from .base import Commandment

NUMBER = 11
NAME = "Small functions"


@dataclass(frozen=True)
class RuleConfig:
    loc_budget: int = 50
    slope: float = 2.0
    violation_threshold: int = 50
    # Score v3: statements above which a function is flagged (statements, not
    # lines: fastapi has 77 functions over 50 lines that are under 15
    # statements).
    # Budget from the 80-repository Benchmark (2026-12-11): statement-weighted
    # 80th percentile of the pooled units, 31 (p70 23, p90 50).
    statement_budget: int = 30


class SmallFunctions(Commandment):
    number = NUMBER
    name = NAME
    RuleConfig = RuleConfig

    def evaluate(self, codebase, config: RuleConfig) -> CommandmentResult:
        funcs = list(iter_functions(codebase))
        if not funcs:
            return self.not_measured()

        locs = [f.non_blank_loc for f in funcs]
        p95 = percentile(locs, 95)
        score = clamp(100 - config.slope * max(0, p95 - config.loc_budget))

        violations = sorted(
            (
                {
                    "file": f.file.relpath,
                    "line": f.lineno,
                    "function": f.qualname or f.name,
                    "loc": f.non_blank_loc,
                }
                for f in funcs
                if f.non_blank_loc > config.violation_threshold
            ),
            key=lambda v: v["loc"],
            reverse=True,
        )[:50]

        return CommandmentResult(
            number=NUMBER,
            name=NAME,
            metric=round(p95, 2),
            score_contribution=score,
            status="measured",
            detail={"p95_loc": round(p95, 2), "function_count": len(funcs)},
            violations=violations,
        )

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
