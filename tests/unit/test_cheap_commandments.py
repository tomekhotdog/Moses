"""Each cheap rule should flag the bad fixture more than the good fixture."""

from __future__ import annotations

import pytest

from moses.commandments.c11_small_functions import SmallFunctions
from moses.commandments.c13_few_parameters import FewParameters
from moses.commandments.c14_shallow_nesting import ShallowNesting
from moses.commandments.c18_empty_catch import NoEmptyCatch
from moses.commandments.c25_magic_numbers import NoMagicNumbers
from moses.tablets import statement_share

CHEAP_RULES = [SmallFunctions, ShallowNesting, NoEmptyCatch, NoMagicNumbers]


def _share(rule_cls, codebase) -> float:
    return statement_share(rule_cls().detect(codebase, rule_cls.RuleConfig()), codebase.files)


@pytest.mark.parametrize("rule_cls", CHEAP_RULES)
def test_bad_is_flagged_more_than_good(rule_cls, bad_codebase, good_codebase):
    assert _share(rule_cls, bad_codebase) > _share(rule_cls, good_codebase)


def test_empty_catch_fires_on_bad(bad_codebase):
    assert len(NoEmptyCatch().detect(bad_codebase, NoEmptyCatch.RuleConfig())) >= 2


def test_empty_catch_clean_on_good(good_codebase):
    assert NoEmptyCatch().detect(good_codebase, NoEmptyCatch.RuleConfig()) == []


def test_magic_numbers_fire_on_bad(bad_codebase):
    assert NoMagicNumbers().detect(bad_codebase, NoMagicNumbers.RuleConfig())


def test_magic_numbers_excludes_allowed(good_codebase):
    # 0, 1 and -1 are never magic.
    found = NoMagicNumbers().detect(good_codebase, NoMagicNumbers.RuleConfig())
    assert not {0, 1, -1} & {value for v in found for value in v.detail["values"]}


def test_small_functions_flags_long(bad_codebase):
    found = SmallFunctions().detect(bad_codebase, SmallFunctions.RuleConfig())
    assert any(v.detail["statements"] > SmallFunctions.RuleConfig().statement_budget for v in found)


def test_few_parameters_flags_wide(bad_codebase):
    found = FewParameters().detect(bad_codebase, FewParameters.RuleConfig())
    assert any(v.detail["params"] >= 4 for v in found)


def test_shallow_nesting_flags_deep(bad_codebase):
    found = ShallowNesting().detect(bad_codebase, ShallowNesting.RuleConfig())
    assert any(v.detail["depth"] >= 4 for v in found)
