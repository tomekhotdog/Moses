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


def _assert_count(node: ast.AST) -> int:
    """assert statements, unittest-style self.assert*(...), and pytest.raises.

    The ``.raises`` match is unqualified (any ``obj.raises(...)`` counts) —
    resolving the call's origin isn't worth import tracking here."""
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
        # A tests-only tree (src_loc == 0) gets full ratio credit: there is no
        # untested source to penalise, and unlike zero-tests this degeneracy
        # cannot reward deleting code (the other rules still judge what's left).
        ratio = test_loc / src_loc if src_loc else 1.0
        s_ratio = clamp(100.0 * min(1.0, ratio / config.full_credit_ratio))

        # Accepted residual: both signals can be padded (junk test LOC,
        # tautological `assert True` loops). Deterministic AST analysis cannot
        # judge assertion *meaning*; the LLM Judge in the calibration corpus is
        # the backstop, as for C7's aliasing gap. Pinned in
        # test_adversarial_gaming.py.
        violations = []
        assert_counts = []
        for f in iter_functions(codebase):
            # Test function = pytest's own discovery convention (name prefix in
            # a test file). Known approximation: `testify_*` helpers and nested
            # `test_*` defs are counted; fixtures are not excluded.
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
