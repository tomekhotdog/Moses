"""Splitting a function into single-use private helpers must not improve the
Complexity Tablet: a helper used once is part of its caller."""

from __future__ import annotations

import ast
import textwrap
from pathlib import Path

from moses.commandments._complexity import folded_functions
from moses.commandments.c12_cognitive_complexity import LowCognitiveComplexity
from moses.engine import run

FIXTURES = Path(__file__).parent.parent.parent / "evals" / "validity" / "fixtures" / "helper_split"


def _groups(source: str):
    return {g.qualname: g for g in folded_functions(ast.parse(textwrap.dedent(source)))}


def _complexity_share(path: Path) -> float:
    (tablet,) = [t for t in run(path).tablets if t.name == "Complexity"]
    return tablet.flagged_share


def test_extracting_single_use_helpers_does_not_improve_complexity():
    before = _complexity_share(FIXTURES / "before.py")
    after = _complexity_share(FIXTURES / "after.py")
    assert before == 1.0
    assert after >= before - 0.01


def test_single_use_private_helper_folds_into_its_caller():
    groups = _groups(
        """
        def caller(xs):
            for x in xs:
                _helper(x)

        def _helper(x):
            if x:
                return 1
        """
    )
    assert list(groups) == ["caller"]
    assert len(groups["caller"].members) == 2
    assert groups["caller"].cognitive == 2  # for +1, helper's if +1
    assert groups["caller"].cyclomatic == 3  # 2 + 2 - 1


def test_helper_used_twice_stands_alone():
    groups = _groups(
        """
        def a():
            return _shared()

        def b():
            return _shared()

        def _shared():
            return 1
        """
    )
    assert sorted(groups) == ["_shared", "a", "b"]


def test_public_function_is_never_folded():
    groups = _groups(
        """
        def caller():
            return helper()

        def helper():
            return 1
        """
    )
    assert sorted(groups) == ["caller", "helper"]


def test_methods_fold_through_self_within_their_class_only():
    groups = _groups(
        """
        class A:
            def run(self):
                return self._step()

            def _step(self):
                return 1

        class B:
            def _step(self):
                return 2
        """
    )
    assert sorted(groups) == ["A.run", "B._step"]


def test_mutually_recursive_private_helpers_are_not_lost():
    groups = _groups(
        """
        def _ping():
            return _pong()

        def _pong():
            return _ping()
        """
    )
    members = [m.name for g in groups.values() for m in g.members]
    assert sorted(members) == ["_ping", "_pong"]


def test_detect_reports_the_folded_complexity_on_the_caller(make_codebase):
    codebase = make_codebase({"after.py": (FIXTURES / "after.py").read_text(encoding="utf-8")})
    found = LowCognitiveComplexity().detect(codebase, LowCognitiveComplexity.RuleConfig())
    assert [(v.symbol, v.reason, v.line) for v in found] == [("settle", "over_budget", 1)]
    assert found[0].detail["folded_helpers"] == 3
