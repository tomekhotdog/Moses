"""RuleConfig: explicit, typed Budgets threaded into detect."""

from __future__ import annotations

import pytest

from moses.commandments.c06_define_errors_out import DefineErrorsOut
from moses.commandments.c11_small_functions import SmallFunctions
from moses.commandments.c13_few_parameters import FewParameters
from moses.commandments.c14_shallow_nesting import ShallowNesting
from moses.commandments.c29_composition import Composition


@pytest.mark.parametrize(
    "rule_cls, strict, lenient",
    [
        (FewParameters, {"violation_threshold": 1}, {"violation_threshold": 10}),
        (DefineErrorsOut, {"raise_budget": 1}, {"raise_budget": 10}),
        (ShallowNesting, {"violation_threshold": 1}, {"violation_threshold": 10}),
        (SmallFunctions, {"statement_budget": 1}, {"statement_budget": 1000}),
        (Composition, {"budget": 0.0}, {"budget": 10.0}),
    ],
)
def test_a_tighter_budget_flags_more(rule_cls, strict, lenient, bad_codebase):
    tight = rule_cls().detect(bad_codebase, rule_cls.RuleConfig(**strict))
    loose = rule_cls().detect(bad_codebase, rule_cls.RuleConfig(**lenient))
    assert len(tight) > len(loose)


def test_default_rule_params_covers_all_implemented():
    from moses.commandments import ALL_COMMANDMENTS, default_rule_configs

    params = default_rule_configs()
    for cmd in ALL_COMMANDMENTS:
        assert cmd.number in params  # every implemented rule has default RuleConfig
