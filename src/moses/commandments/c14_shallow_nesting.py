"""Commandment 14 — Shallow nesting.

Metric: p95 of max nesting depth across functions.
Counts If/For/While/Try/TryStar/With/AsyncFor/AsyncWith/Match.
Curve:  100 − 25·max(0, p95 − 2).
"""

from __future__ import annotations

import ast
from dataclasses import dataclass

from ..models import CommandmentResult, Violation
from ._ast_helpers import clamp, iter_functions, percentile
from ._complexity import nesting_depth
from .base import Commandment

NUMBER = 14
NAME = "Shallow nesting"


@dataclass(frozen=True)
class RuleConfig:
    depth_budget: int = 2
    slope: float = 25.0
    # Budget from the 80-repository Benchmark (2026-12-11): statement-weighted
    # 80th percentile of the pooled units, 3 (p70 2, p90 4); flagged at or
    # above 4, the first Budget that leaves 80% of statements unflagged.
    violation_threshold: int = 4


_NESTING = (
    ast.If,
    ast.For,
    ast.While,
    ast.Try,
    ast.With,
    ast.AsyncFor,
    ast.AsyncWith,
    # match_case is intentionally absent: Match itself adds the level; counting
    # cases too would double-charge match vs. the equivalent if/elif chain.
    ast.Match,
    ast.TryStar,
)


def _max_depth(node: ast.AST, depth: int = 0) -> int:
    best = depth
    for child in ast.iter_child_nodes(node):
        if isinstance(child, _NESTING):
            best = max(best, _max_depth(child, depth + 1))
        else:
            best = max(best, _max_depth(child, depth))
    return best


class ShallowNesting(Commandment):
    number = NUMBER
    name = NAME
    RuleConfig = RuleConfig

    def evaluate(self, codebase, config: RuleConfig) -> CommandmentResult:
        depths = []
        violations = []
        for f in iter_functions(codebase):
            d = _max_depth(f.node)
            depths.append(d)
            if d >= config.violation_threshold:
                violations.append(
                    {
                        "file": f.file.relpath,
                        "line": f.lineno,
                        "function": f.qualname or f.name,
                        "depth": d,
                    }
                )

        if not depths:
            return self.not_measured()

        p95 = percentile([float(d) for d in depths], 95)
        score = clamp(100 - config.slope * max(0, p95 - config.depth_budget))
        violations.sort(key=lambda v: v["depth"], reverse=True)

        return CommandmentResult(
            number=NUMBER,
            name=NAME,
            metric=round(p95, 2),
            score_contribution=score,
            status="measured",
            detail={"p95_depth": round(p95, 2), "function_count": len(depths)},
            violations=violations[:50],
        )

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
