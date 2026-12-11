"""The ValiditySuite's own machinery: a wrong accuracy function or a transform
that changes the program would make every later finding meaningless."""

from __future__ import annotations

import ast
import json
import re

from evals.validity.checks import (
    CheckResult,
    beats_size,
    helper_split,
    pairwise_accuracy,
    reformatted,
    render_report,
    spread,
    tier_pairs,
)


def test_pairwise_accuracy_counts_correctly_ordered_pairs():
    assert pairwise_accuracy([(90.0, 40.0), (70.0, 80.0), (60.0, 10.0), (50.0, 50.0)]) == 0.625
    assert pairwise_accuracy([]) is None


def test_pairs_with_a_missing_measure_count_as_ties():
    assert pairwise_accuracy([(None, 40.0), (90.0, 40.0)]) == 0.75


def test_tier_pairs_need_both_tiers(tmp_path):
    questions = {"q1": ["synth_clean.py", "synth_primitive.py"], "q2": ["synth_clean.py"]}
    for question, names in questions.items():
        (tmp_path / question).mkdir()
        for name in names:
            (tmp_path / question / name).write_text("x = 1\n", encoding="utf-8")
    assert [(a.parent.name, b.name) for a, b in tier_pairs(tmp_path)] == [
        ("q1", "synth_primitive.py")
    ]


def test_reformatting_keeps_the_program():
    source = "def f(a,\n      b):\n\n    # why\n    return (a +\n            b)\n"
    assert ast.dump(ast.parse(reformatted(source))) == ast.dump(ast.parse(source))
    assert reformatted(source) != source


def test_helper_split_invariance_holds():
    result = helper_split()
    assert result.passed is True, result.summary


def test_spread_names_a_tablet_that_does_not_tell_repositories_apart(tmp_path):
    # A Tablet flagged at 80-85% everywhere says more about its Budgets than
    # about the code; so does a Commandment that fires in every repository.
    metrics = [
        {
            "name": "a",
            "tablets": {"Complexity": 0.80, "Tests": 0.1},
            "commandments": {"11": 0.2, "12": 0.0},
        },
        {
            "name": "b",
            "tablets": {"Complexity": 0.85, "Tests": 0.6},
            "commandments": {"11": 0.4, "12": 0.3},
        },
    ]
    path = tmp_path / "metrics.json"
    path.write_text(json.dumps(metrics), encoding="utf-8")
    result = spread(path)
    assert result.passed is None  # two repositories are too few to gate on
    assert "range under 0.20: Complexity;" in result.summary
    assert "5–95% of repositories: #11" in result.summary
    assert spread(tmp_path / "missing.json").summary == "no Benchmark metrics yet"


def test_report_has_a_line_per_check():
    report = render_report([
        CheckResult("Beats size", False, "0.50 vs 0.58"),
        CheckResult("Spread", None, "seed Benchmark", rows=[("#12", "5 of 5")]),
    ])
    assert "| Beats size | FAIL | 0.50 vs 0.58 |" in report
    assert "| Spread | REPORTED | seed Benchmark |" in report
    assert "#12" in report


def test_detail_tables_have_the_header_and_delimiter_rows_markdown_needs():
    # Without a header row and a delimiter row of the same width, Markdown
    # renders the detail rows as one paragraph of pipes, not as a table.
    report = render_report([
        CheckResult("Beats size", True, "0.96 vs 0.88", rows=[("Score (v2)", "0.96")]),
        CheckResult("Spread", None, "seed Benchmark", rows=[("#12", "5 of 5", "0.4 to 0.7")]),
    ])
    lines = report.splitlines()
    for heading, data_row in [
        ("## Beats size", "| Score (v2) | 0.96 |"),
        ("## Spread", "| #12 | 5 of 5 | 0.4 to 0.7 |"),
    ]:
        blank, header, delimiter, first = lines[lines.index(heading) + 1 :][:4]
        assert blank == ""
        assert re.fullmatch(r"\|(-+\|)+", delimiter)
        assert header.count("|") == delimiter.count("|") == data_row.count("|")
        assert first == data_row


def test_helper_split_fails_instead_of_crashing_when_complexity_is_unmeasured(tmp_path):
    # One check raising takes the whole report with it, and a check that could
    # not measure must not read as a pass either.
    for name in ("before.py", "after.py"):
        (tmp_path / name).write_text("x = 1\n", encoding="utf-8")  # no function to measure
    result = helper_split(tmp_path)
    assert result.passed is False
    assert "not measured" in result.summary


def test_beats_size_fails_instead_of_crashing_on_a_corpus_without_pairs(tmp_path):
    result = beats_size(tmp_path)
    assert result.passed is False
    assert "no tier pairs" in result.summary
