"""Budgets are proposed from per-unit values recorded by the Benchmark build.
A proposal is only worth something if a unit over the proposed Budget is a
unit the detector would flag at it, and if what the unit is said to cover is
what its Spans add to the Commandment's FlaggedShare."""

from __future__ import annotations

from collections import Counter
from dataclasses import replace
from pathlib import Path

import pytest

from evals.benchmark.units import BUDGETS, measure_units, share_at
from moses.commandments import ALL_COMMANDMENTS, PREVIEW_COMMANDMENTS
from moses.commandments._complexity import function_masses
from moses.loader import load_codebase
from moses.tablets import mass_share, statement_share

# Moses itself: sixty modules with classes, closures, helpers, ladders
# and an import graph, so that every Budget has units on both sides of a cut.
SOURCE = Path(__file__).parents[2] / "src" / "moses"
DETECTORS = {c.number: c for c in (*ALL_COMMANDMENTS, *PREVIEW_COMMANDMENTS)}
REASONS = {
    "1.depth_budget": "shallow_module",
    "2.floor": "high_coupling",
    "5.required_budget": "too_many_required",
    "6.raise_budget": "wide_raise_surface",
    "8.fanout_budget": "fan_out",
    "8.god_threshold": "god_module",
    "9.min_public_name_len": "short_public_name",
    "9.live_range_budget": "cryptic_name",
    "11.statement_budget": "over_length",
    "12.violation_threshold": "over_budget",
    "13.violation_threshold": "too_many_parameters",
    "14.violation_threshold": "too_deep",
    "23.gap_budget": "long_lived_local",
    "27.primitive_budget": "primitive_signature",
    "29.budget": "deep_inheritance",
    "31.floor": "class_too_complex",
    "32.try_budget": "try_heavy",
    "32.ladder_budget": "isinstance_ladder",
}
# Rules whose Violations are not one per unit: a module's surface functions,
# a class's coupled statements, a module's imports, a class's header (which
# starts at its first decorator). Compared per file, by what they cover.
PER_FILE = {"1.depth_budget", "2.floor", "8.fanout_budget", "8.god_threshold", "29.budget"}


@pytest.fixture(scope="module")
def judged():
    codebase = load_codebase(SOURCE)
    return codebase.without_tests(), measure_units(codebase)


def _cut(budget, values):
    """A Budget inside the observed range, so that units fall on both sides."""
    distinct = sorted(set(values))
    assert len(distinct) >= 2, f"{budget.key}: the fixture has one value only, {distinct}"
    return distinct[(len(distinct) - 1) // 2] if budget.flags == ">" else distinct[len(distinct) // 2]


@pytest.fixture(scope="module", params=sorted(REASONS))
def at_a_cut(request, judged):
    """One Budget set inside its observed range: its units, its cut, and what
    the detector finds at that cut (#12 flags the helpers folded into a
    function with it, under a reason of their own)."""
    source, units = judged
    budget, _extract = BUDGETS[request.param]
    cut = _cut(budget, [row[2] for row in units["budgets"][budget.key]])
    detector = DETECTORS[budget.rule]
    found = detector.detect(source, replace(detector.RuleConfig(), **{budget.field: cut}))
    reasons = {REASONS[budget.key], "folded_into_over_budget"}
    return budget, units, cut, [v for v in found if v.reason in reasons]


def test_every_budget_is_listed():
    assert set(BUDGETS) == set(REASONS)


def test_a_unit_over_the_budget_is_what_the_detector_flags(at_a_cut):
    budget, units, cut, found = at_a_cut
    found = [v for v in found if v.reason == REASONS[budget.key]]
    rows = units["budgets"][budget.key]
    files = units["files"]
    flagged = [row for row in rows if budget.flagged(row[2], cut)]
    assert flagged and len(flagged) < len(rows)
    if budget.key in PER_FILE:
        expected = Counter()
        for row in flagged:
            expected[files[row[0]]] += len(row[4])  # one Violation per Span
        assert Counter(v.file for v in found) == expected
    else:
        assert Counter((v.file, v.line) for v in found) == Counter((files[r[0]], r[1]) for r in flagged)


def test_what_a_unit_covers_is_what_its_spans_add_to_the_share(judged, at_a_cut):
    source, _units = judged
    budget, units, cut, found = at_a_cut
    if budget.by_mass:
        expected = mass_share(found, function_masses(source))
    else:
        expected = statement_share(found, source.files)
    assert share_at(budget, units, cut) == pytest.approx(expected, abs=1e-9)


def test_units_are_measured_on_the_source_alone(tmp_path):
    # Every Budget belongs to a source Tablet: a long test must not move #11.
    long_body = "\n".join(f"    x{i} = {i}" for i in range(40))
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "a.py").write_text("def short():\n    return 1\n", encoding="utf-8")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_a.py").write_text(f"def test_long():\n{long_body}\n", encoding="utf-8")
    units = measure_units(load_codebase(tmp_path))
    assert units["files"] == ["pkg/a.py"]
    assert [row[2] for row in units["budgets"]["11.statement_budget"]] == [2]
    assert units["statements"] == 2


REDEFINED = '''
import sys

if sys.version_info > (3,):
    def run(x):
        if x == 1:
            return 1
        elif x == 2:
            return 2
        elif x == 3:
            return 3
        elif x == 4:
            return 4
        return 0
else:
    def run(x):
        return _helper(x) + _other(x)


def _helper(x):
    return x


def _other(x):
    return [y for y in range(x)]
'''


def test_a_function_defined_twice_covers_only_its_own_helpers(tmp_path):
    # The second `run` folds both helpers in; the first, flagged, has none.
    # Matching helpers to their function by name gave the first all of them.
    (tmp_path / "a.py").write_text(REDEFINED, encoding="utf-8")
    codebase = load_codebase(tmp_path)
    budget, _extract = BUDGETS["12.violation_threshold"]
    detector = DETECTORS[12]
    found = detector.detect(codebase, replace(detector.RuleConfig(), violation_threshold=4))
    assert [(v.symbol, v.line) for v in found] == [("run", 5)]
    expected = mass_share(found, function_masses(codebase))
    assert share_at(budget, measure_units(codebase), 4) == pytest.approx(expected)


def test_a_module_depth_is_not_rounded(tmp_path):
    # A depth of 1.6667 reads 1.67 rounded: a Budget of 1.67 would flag it,
    # the unit file would say it is not flagged.
    (tmp_path / "a.py").write_text("def f(a, b):\n    x = a\n    y = b\n    z = x\n    return y\n", encoding="utf-8")
    (value,) = [row[2] for row in measure_units(load_codebase(tmp_path))["budgets"]["1.depth_budget"]]
    assert value == pytest.approx(5 / 3, abs=1e-12)
