"""Commandment 5 — Pull complexity downward.

Metric: mean count of required (no-default) public params per public function
(including methods and nested functions). Curve: 100 − 20·max(0, M − 1).
"""

from __future__ import annotations

from dataclasses import dataclass

from ..models import CommandmentResult
from ._ast_helpers import clamp, is_dunder, is_private, iter_functions, mean, required_param_count

NUMBER = 5
NAME = "Pull complexity downward"


@dataclass(frozen=True)
class RuleConfig:
    budget: float = 1.0
    slope: float = 20.0


class PullComplexityDown:
    number = NUMBER
    name = NAME
    RuleConfig = RuleConfig

    @property
    def weight(self) -> int:
        from ..config import WEIGHTS

        return WEIGHTS[NUMBER]

    def evaluate(self, codebase, config: RuleConfig) -> CommandmentResult:
        counts = []
        violations = []
        for f in iter_functions(codebase):
            if is_private(f.name) or is_dunder(f.name):
                continue
            n = required_param_count(f.node, skip_self=True)
            counts.append(n)
            if n >= 3:
                violations.append(
                    {
                        "file": f.file.relpath,
                        "line": f.lineno,
                        "function": f.qualname or f.name,
                        "required_params": n,
                    }
                )

        if not counts:
            return CommandmentResult(NUMBER, NAME, self.weight, status="not_measured")

        m = mean(counts)
        score = clamp(100 - config.slope * max(0, m - config.budget))
        violations.sort(key=lambda v: v["required_params"], reverse=True)

        return CommandmentResult(
            number=NUMBER,
            name=NAME,
            weight=self.weight,
            metric=round(m, 2),
            score_contribution=score,
            status="measured",
            detail={"mean_required_params": round(m, 2), "function_count": len(counts)},
            violations=violations[:50],
        )
