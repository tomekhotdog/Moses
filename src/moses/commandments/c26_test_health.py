"""Commandment 26 — Test health.

A test-free codebase must never grade well: zero tests is MEASURED with score
0, never not_measured (spec invariant 6). Score blends the test/source
non-blank-LOC ratio (saturating at full_credit_ratio) with assertion density
across test functions. Metric: the ratio.
"""

from __future__ import annotations

import ast
from dataclasses import dataclass

from ..models import CommandmentResult
from ._ast_helpers import clamp, iter_functions
from .base import Commandment

NUMBER = 26
NAME = "Test health"


@dataclass(frozen=True)
class RuleConfig:
    full_credit_ratio: float = 0.5   # test LOC / source LOC at which the ratio signal saturates
    ratio_weight: float = 0.7
    assert_weight: float = 0.3
    asserts_per_test_budget: float = 1.0


def _assert_count(node) -> int:
    """assert statements, unittest-style self.assert*(...), and pytest.raises."""
    count = 0
    for n in ast.walk(node):
        if isinstance(n, ast.Assert):
            count += 1
        elif isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute):
            if n.func.attr.startswith("assert") or n.func.attr == "raises":
                count += 1
    return count


class TestHealth(Commandment):
    number = NUMBER
    name = NAME
    RuleConfig = RuleConfig

    def evaluate(self, codebase, config: RuleConfig) -> CommandmentResult:
        sources = [f for f in codebase.files if not f.is_test]
        tests = [f for f in codebase.files if f.is_test]
        if not sources and not tests:
            return self.not_measured()

        src_loc = sum(f.non_blank_loc for f in sources)
        test_loc = sum(f.non_blank_loc for f in tests)
        ratio = test_loc / src_loc if src_loc else 1.0
        s_ratio = clamp(100.0 * min(1.0, ratio / config.full_credit_ratio))

        violations = []
        assert_counts = []
        for f in iter_functions(codebase):
            if not f.file.is_test or not f.name.startswith("test"):
                continue
            n = _assert_count(f.node)
            assert_counts.append(n)
            if n == 0:
                violations.append(
                    {"file": f.file.relpath, "line": f.lineno,
                     "function": f.qualname or f.name, "reason": "no_assertions"}
                )
        if assert_counts:
            density = sum(assert_counts) / len(assert_counts)
            s_assert = clamp(100.0 * min(1.0, density / config.asserts_per_test_budget))
        else:
            s_assert = 0.0

        score = clamp(config.ratio_weight * s_ratio + config.assert_weight * s_assert)

        return CommandmentResult(
            number=NUMBER,
            name=NAME,
            metric=round(ratio, 3),
            score_contribution=score,
            status="measured",
            detail={"test_loc": test_loc, "source_loc": src_loc,
                    "test_functions": len(assert_counts),
                    "s_ratio": round(s_ratio, 2), "s_assert": round(s_assert, 2)},
            violations=violations[:50],
        )
