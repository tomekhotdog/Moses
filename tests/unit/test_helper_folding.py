"""Splitting a function into private helpers that only it uses must not improve
the Complexity Tablet: such a helper is part of its caller."""

from __future__ import annotations

import ast
import textwrap
from pathlib import Path

from moses.commandments._complexity import folded_functions
from moses.commandments.c12_cognitive_complexity import LowCognitiveComplexity
from moses.engine import run

FIXTURES = Path(__file__).parent.parent.parent / "evals" / "validity" / "fixtures" / "helper_split"


def _folded(source: str):
    return {f.qualname: f for f in folded_functions(ast.parse(textwrap.dedent(source)))}


def _member_names(function) -> list[str]:
    return [name for name, _node in function.members]


def _complexity_share(path: Path) -> float:
    (tablet,) = [t for t in run(path).tablets if t.name == "Complexity"]
    return tablet.flagged_share


def test_extracting_single_use_helpers_does_not_improve_complexity():
    before = _complexity_share(FIXTURES / "before.py")
    after = _complexity_share(FIXTURES / "after.py")
    assert before == 1.0
    assert after >= before - 0.01


def test_a_private_helper_folds_into_the_one_function_that_uses_it():
    folded = _folded(
        """
        def caller(xs):
            for x in xs:
                _helper(x)

        def _helper(x):
            if x:
                return 1
        """
    )
    assert list(folded) == ["caller"]
    assert _member_names(folded["caller"]) == ["caller", "_helper"]
    assert folded["caller"].cognitive == 2  # for +1, helper's if +1
    assert folded["caller"].cyclomatic == 3  # 2 + 2 - 1


def test_calling_a_helper_twice_does_not_make_it_shared():
    # Otherwise one extra call would buy back everything the split gained.
    folded = _folded(
        """
        def caller(a):
            alias = _helper
            return _helper(a) + _helper(a)

        def _helper(x):
            if x:
                return 1
        """
    )
    assert list(folded) == ["caller"]


def test_a_helper_with_two_callers_stands_alone():
    folded = _folded(
        """
        def a():
            return _shared()

        def b():
            return _shared()

        def _shared():
            return 1
        """
    )
    assert sorted(folded) == ["_shared", "a", "b"]


def test_a_helper_used_outside_any_function_stands_alone():
    folded = _folded(
        """
        def caller():
            return _helper()

        def _helper():
            return 1

        DEFAULT = _helper()

        @_decorate
        def decorated():
            return 1

        def _decorate(fn):
            return fn
        """
    )
    assert sorted(folded) == ["_decorate", "_helper", "caller", "decorated"]


def test_a_public_function_is_never_folded():
    folded = _folded(
        """
        def caller():
            return helper()

        def helper():
            return 1
        """
    )
    assert sorted(folded) == ["caller", "helper"]


def test_methods_fold_through_self_within_their_class_only():
    folded = _folded(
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
    assert sorted(folded) == ["A.run", "B._step"]


def test_a_chain_of_helpers_folds_into_its_root_wherever_they_are_defined():
    folded = _folded(
        """
        def _leaf(x):
            return x

        def _middle(x):
            return _leaf(x)

        def root(x):
            return _middle(x)
        """
    )
    assert list(folded) == ["root"]
    assert _member_names(folded["root"]) == ["root", "_leaf", "_middle"]


def test_helpers_that_only_use_each_other_are_not_lost():
    folded = _folded(
        """
        def _ping():
            return _pong()

        def _pong():
            return _ping() + _extra()

        def _extra():
            return 1
        """
    )
    assert sorted(folded) == ["_ping", "_pong"]
    assert _member_names(folded["_pong"]) == ["_pong", "_extra"]


def test_every_piece_of_an_over_budget_function_is_flagged(make_codebase):
    codebase = make_codebase({"after.py": (FIXTURES / "after.py").read_text(encoding="utf-8")})
    found = LowCognitiveComplexity().detect(codebase, LowCognitiveComplexity.RuleConfig())
    assert [(v.symbol, v.reason) for v in found] == [
        ("settle", "over_budget"),
        ("_priced", "folded_into_over_budget"),
        ("_discounted", "folded_into_over_budget"),
        ("_fees", "folded_into_over_budget"),
    ]
    assert found[0].detail["folded_helpers"] == 3
    assert all(v.detail == {"folded_into": "settle"} for v in found[1:])


def test_folding_is_what_flags_the_split_version(make_codebase):
    # Judged alone, no piece of the split function is over the Budget.
    tree = ast.parse((FIXTURES / "after.py").read_text(encoding="utf-8"))
    (settle,) = folded_functions(tree)
    rule, config = LowCognitiveComplexity(), LowCognitiveComplexity.RuleConfig()
    for _name, node in settle.members:
        assert rule.detect(make_codebase({"one.py": ast.unparse(node)}), config) == []
    assert settle.cognitive >= config.violation_threshold
