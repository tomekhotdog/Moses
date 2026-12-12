"""Coverage for the heavier (structural) commandments.

Two kinds of assertions:
- The bad fixture should have no smaller a share flagged than the good one.
- Rules with an unambiguous violation in the fixture should actually fire.
"""

from __future__ import annotations

import pytest

from moses.commandments.c01_deep_modules import DeepModules
from moses.commandments.c02_loose_coupling import LooseCoupling
from moses.commandments.c03_pass_through import PassThrough
from moses.commandments.c05_pull_complexity_down import PullComplexityDown
from moses.commandments.c06_define_errors_out import DefineErrorsOut
from moses.commandments.c12_cognitive_complexity import LowCognitiveComplexity
from moses.commandments.c15_command_query import CommandQuery
from moses.commandments.c16_dry import DRY
from moses.commandments.c17_commented_out_code import NoCommentedOutCode
from moses.commandments.c21_cohesive_classes import CohesiveClasses
from moses.commandments.c22_law_of_demeter import LawOfDemeter
from moses.commandments.c23_narrow_scope import NarrowScope
from moses.commandments.c24_immutability import Immutability
from moses.commandments.c29_composition import Composition
from moses.commandments.c31_class_complexity import ClassComplexity
from moses.engine import run

HEAVIER_RULES = [
    DeepModules,
    LooseCoupling,
    PassThrough,
    PullComplexityDown,
    DefineErrorsOut,
    LowCognitiveComplexity,
    CommandQuery,
    DRY,
    NoCommentedOutCode,
    CohesiveClasses,
    LawOfDemeter,
    NarrowScope,
    Immutability,
    Composition,
    ClassComplexity,
]


# DeepModules flags modules whose statements per unit of public surface are
# few; the very small good fixture is legitimately shallow, so "bad flagged
# more than good" does not hold for it. The other tests exercise it.
# The good fixture gives these nothing to judge (detect returns None), so
# they cannot be compared on it; test_unjudged_on_the_good_fixture pins that.
_UNJUDGED_ON_GOOD = [CohesiveClasses, NarrowScope, Immutability]
_MONOTONIC_RULES = [r for r in HEAVIER_RULES if r is not DeepModules and r not in _UNJUDGED_ON_GOOD]


def _shares(verdict) -> dict[int, float]:
    return {c["number"]: c["flagged_share"] for c in verdict.commandments if c["status"] == "measured"}


@pytest.fixture(scope="module")
def fixture_shares():
    from pathlib import Path

    fixtures = Path(__file__).parents[1] / "fixtures"
    return _shares(run(fixtures / "bad_example")), _shares(run(fixtures / "good_example"))


@pytest.mark.parametrize("rule_cls", _MONOTONIC_RULES)
def test_bad_is_flagged_no_less_than_good(rule_cls, fixture_shares):
    bad, good = fixture_shares
    assert bad[rule_cls.number] >= good[rule_cls.number]


@pytest.mark.parametrize("rule_cls", _UNJUDGED_ON_GOOD)
def test_unjudged_on_the_good_fixture(rule_cls, good_codebase, bad_codebase):
    assert rule_cls().detect(good_codebase, rule_cls.RuleConfig()) is None
    assert rule_cls().detect(bad_codebase, rule_cls.RuleConfig())


@pytest.mark.parametrize("rule_cls", HEAVIER_RULES)
def test_every_violation_is_the_rules_and_lies_in_the_codebase(rule_cls, bad_codebase):
    found = rule_cls().detect(bad_codebase, rule_cls.RuleConfig())
    assert found is None or isinstance(found, list)
    files = {f.relpath for f in bad_codebase.files}
    for v in found or []:
        assert v.commandment == rule_cls.number
        assert v.file in files and v.reason


def test_pass_through_fires(bad_codebase):
    found = PassThrough().detect(bad_codebase, PassThrough.RuleConfig())
    names = {v.symbol for v in found}
    assert any("delegate" in n for n in names)
    assert any("forward" in n for n in names)


def test_commented_out_code_fires(bad_codebase):
    found = NoCommentedOutCode().detect(bad_codebase, NoCommentedOutCode.RuleConfig())
    assert len(found) >= 1


def test_commented_out_code_clean_on_good(good_codebase):
    assert NoCommentedOutCode().detect(good_codebase, NoCommentedOutCode.RuleConfig()) == []


def test_dry_fires(bad_codebase):
    assert DRY().detect(bad_codebase, DRY.RuleConfig())


def test_law_of_demeter_fires(bad_codebase):
    assert len(LawOfDemeter().detect(bad_codebase, LawOfDemeter.RuleConfig())) >= 1


def test_composition_flags_deep_inheritance(bad_codebase):
    # The fixture's hierarchy is three deep: sized to a Budget of one layer.
    found = Composition().detect(bad_codebase, Composition.RuleConfig(budget=1.0))
    assert found
