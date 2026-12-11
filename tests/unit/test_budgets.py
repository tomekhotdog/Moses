"""Budgets are proposed from the Benchmark's pooled per-unit values, each
unit weighted by its statements (Alves et al.): a Budget is meant to leave a
share of the *code* unflagged, not a share of the functions, most of which
are a few statements long."""

from __future__ import annotations

import json

import pytest

from evals.benchmark import budgets
from evals.benchmark.budgets import budget_at, propose, weighted_percentile
from evals.benchmark.units import BUDGETS, Budget, share_at
from moses.commandments.c11_small_functions import RuleConfig as SmallFunctionsConfig

ABOVE = Budget(11, "statement_budget", "function", ">")
AT_OR_ABOVE = Budget(14, "violation_threshold", "function", ">=")
BELOW = Budget(1, "depth_budget", "module", "<")
ON_STATEMENTS = Budget(32, "try_budget", "function", ">=")


def test_a_large_unit_weighs_its_statements():
    # Nine 2-statement functions and one of 100: by count the 80th percentile
    # is 2, but 85% of the statements sit in the large one.
    pairs = [(2, 2)] * 9 + [(100, 100)]
    assert weighted_percentile(pairs, 0.8) == 100
    assert weighted_percentile(pairs, 0.1) == 2
    assert weighted_percentile([], 0.8) is None


def test_the_percentile_is_the_value_at_or_below_which_the_share_lies():
    pairs = [(1, 10), (2, 10), (3, 10), (4, 10), (5, 10)]
    assert [weighted_percentile(pairs, q) for q in (0.2, 0.21, 0.8, 0.9, 1.0)] == [1, 2, 4, 5, 5]


def test_the_budget_leaves_the_level_unflagged_in_the_detectors_comparison():
    pairs = [(1, 10), (2, 10), (3, 10), (4, 10), (5, 10)]
    assert budget_at(ABOVE, pairs, 0.8) == 4  # flags 5: 20%
    assert budget_at(AT_OR_ABOVE, pairs, 0.8) == 5  # flags 5: 20%
    assert budget_at(AT_OR_ABOVE, [(1, 10), (5, 90)], 0.8) == 6  # only flagging nothing leaves 80%
    assert budget_at(BELOW, pairs, 0.8) == 2  # flags 1: 20%
    assert budget_at(BELOW, [(1.5, 50), (2.5, 50)], 0.8) == 1.5  # flags nothing


def _units(statements=100, masses=(), rows=None):
    return {"statements": statements, "masses": list(masses), "files": ["a.py", "b.py"], "budgets": rows or {}}


def test_a_statement_flagged_by_two_units_is_counted_once():
    # A function and the closure inside it, both over the Budget.
    rows = {ON_STATEMENTS.key: [[0, 1, 4, 10, [[0, 10]]], [0, 3, 3, 4, [[2, 6]]], [1, 1, 1, 5, [[0, 5]]]]}
    units = _units(statements=40, rows=rows)
    assert share_at(ON_STATEMENTS, units, 3) == pytest.approx(10 / 40)
    assert share_at(ON_STATEMENTS, units, 1) == pytest.approx(15 / 40)  # b.py's range is its own


def test_a_function_mass_flagged_by_two_units_is_counted_once():
    rows = {ABOVE.key: [[0, 1, 30, 30, [0]], [0, 2, 26, 26, [0]], [0, 9, 5, 5, [1]]]}
    units = _units(masses=[3.0, 1.0], rows=rows)
    assert share_at(ABOVE, units, 25) == pytest.approx(0.75)
    assert share_at(ABOVE, units, 1) == pytest.approx(1.0)
    assert share_at(ABOVE, _units(masses=[], rows=rows), 25) is None  # no functions: not measured


def test_a_rule_with_no_units_proposes_nothing_and_flags_nothing():
    rows = propose(lambda: [_units(statements=50)])
    by_budget = {row["budget"]: row for row in rows}
    assert set(by_budget) == set(BUDGETS)
    row = by_budget["31.floor"]
    assert row["units"] == 0 and row["percentiles"] == [None, None, None] and row["budget_at_80"] is None
    assert by_budget["32.try_budget"]["share_at_default"] == {"min": 0.0, "median": 0.0, "max": 0.0}


def test_units_are_pooled_across_repositories(tmp_path):
    # The small repository's long functions count for as much as the large
    # one's: a statement is a statement wherever it lies.
    small = _units(statements=30, rows={ON_STATEMENTS.key: [[0, 1, 3, 30, [[0, 30]]]]})
    large = _units(statements=70, rows={ON_STATEMENTS.key: [[0, 1, 0, 70, [[0, 70]]]]})
    for name, units in (("small", small), ("large", large)):
        (tmp_path / f"{name}.json").write_text(json.dumps({"name": name, "units": units}), encoding="utf-8")
    row = {r["budget"]: r for r in propose(budgets.unit_files(tmp_path))}["32.try_budget"]
    assert row["units"] == 2
    assert row["percentiles"] == [0, 3, 3]  # 70 of the 100 statements read 0
    assert row["budget_at_80"] == 4
    assert row["share_at_default"] == {"min": 0.0, "median": 0.5, "max": 1.0}


def test_the_report_names_every_budget_and_its_default(tmp_path, capsys):
    units = _units(rows={BELOW.key: [[0, 1, 5 / 3, 5, [[0, 3]]]]})  # a depth prints in four digits
    (tmp_path / "a.json").write_text(json.dumps({"name": "a", "units": units}), encoding="utf-8")
    budgets.main(["--units", str(tmp_path)])
    printed = capsys.readouterr().out
    assert "from 1 Benchmark repositories" in printed
    for key in BUDGETS:
        assert key in printed
    (row,) = [line for line in printed.splitlines() if "11.statement_budget" in line]
    assert f" {SmallFunctionsConfig().statement_budget} " in row  # the default, on its own row
    assert " 1.667 " in printed and "1.66666" not in printed
