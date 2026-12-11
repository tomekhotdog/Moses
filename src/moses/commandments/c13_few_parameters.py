"""Commandment 13 — Few parameters.

Metric: mean param count across all functions, excluding self/cls and dunders.
Curve:  100 − slope·max(0, M − param_budget).
"""

from __future__ import annotations

from dataclasses import dataclass

from ..models import CommandmentResult, Violation
from ._ast_helpers import clamp, is_dunder, iter_functions, mean, param_names
from .base import Commandment

NUMBER = 13
NAME = "Few parameters"


@dataclass(frozen=True)
class RuleConfig:
    param_budget: int = 2
    slope: float = 25.0
    violation_threshold: int = 4


class FewParameters(Commandment):
    number = NUMBER
    name = NAME
    RuleConfig = RuleConfig

    def evaluate(self, codebase, config: RuleConfig) -> CommandmentResult:
        counts = []
        violations = []
        for f in iter_functions(codebase):
            if is_dunder(f.name):
                continue
            n = len(param_names(f.node, skip_self=True))
            counts.append(n)
            if n >= config.violation_threshold:
                violations.append(
                    {
                        "file": f.file.relpath,
                        "line": f.lineno,
                        "function": f.qualname or f.name,
                        "params": n,
                    }
                )

        if not counts:
            return self.not_measured()

        m = mean(counts)
        score = clamp(100 - config.slope * max(0, m - config.param_budget))
        violations.sort(key=lambda v: v["params"], reverse=True)

        return CommandmentResult(
            number=NUMBER,
            name=NAME,
            metric=round(m, 2),
            score_contribution=score,
            status="measured",
            detail={"mean_params": round(m, 2), "function_count": len(counts)},
            violations=violations[:50],
        )

    def detect(self, codebase, config: RuleConfig) -> list[Violation] | None:
        funcs = [f for f in iter_functions(codebase) if not is_dunder(f.name)]
        if not funcs:
            return None
        found = []
        for f in funcs:
            count = len(param_names(f.node, skip_self=True))
            if count >= config.violation_threshold:
                found.append(
                    Violation(
                        commandment=NUMBER,
                        reason="too_many_parameters",
                        file=f.file.relpath,
                        line=f.lineno,
                        end_line=f.node.end_lineno or f.lineno,
                        symbol=f.qualname or f.name,
                        detail={"params": count},
                    )
                )
        return found
