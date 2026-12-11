"""The ValiditySuite's own machinery: a wrong accuracy function or a transform
that changes the program would make every later finding meaningless."""

from __future__ import annotations

import ast
import json
import re

import pytest

from evals.validity import checks
from evals.validity.checks import (
    CheckResult,
    beats_size,
    helper_split,
    idioms,
    injection,
    reformat_invariance,
    reformatted,
    render_report,
    run_checks,
    sign_test,
    spread,
    tier_pairs,
    without_comments,
)
from moses.commandments import c12_cognitive_complexity
from moses.commandments._complexity import (
    FoldedFunction,
    cognitive,
    cyclomatic,
    top_level_defs,
)


def test_sign_test_is_the_exact_two_sided_binomial():
    assert sign_test(0, 0) == 1.0  # the measures never disagree: nothing to tell
    assert sign_test(2, 0) == 0.5
    assert sign_test(6, 0) == pytest.approx(0.03125)
    assert sign_test(0, 6) == pytest.approx(0.03125)
    assert sign_test(5, 5) == 1.0
    assert sign_test(9, 1) == pytest.approx(22 / 1024)


# Tidy under every Tablet: a function with something behind its signature. A
# one-line function alone in its module is what #1 calls a shallow module, and
# so is one of three statements: #1 flags a module of fewer than 2.8 statements
# per unit of public surface (the Benchmark's 90th percentile); this is 6 / 2.
TIDY = (
    "def tidy(xs):\n    kept = [x for x in xs if x]\n    kept.sort()\n"
    "    unique = list(dict.fromkeys(kept))\n    unique.reverse()\n    return unique\n"
)
TANGLED = """
def tangled(xs):
    total = 0
    for x in xs:
        if x:
            for y in x:
                if y:
                    while y:
                        if y % 2:
                            total += 1
                        y -= 1
    return total
"""
PADDING = "".join(f"X{i} = {i}\n" for i in range(30))


def _corpus(root, pairs):
    """One question per (clean, primitive) pair of sources."""
    for index, (clean, primitive) in enumerate(pairs):
        question = root / f"q{index:02d}"
        question.mkdir()
        (question / "synth_clean.py").write_text(clean, encoding="utf-8")
        (question / "synth_primitive.py").write_text(primitive, encoding="utf-8")
    return root


def test_beats_size_passes_when_quality_and_size_part_ways_often_enough(tmp_path):
    # The clean solution is the longer one in half the pairs and the shorter in
    # the other half, so neither direction of size can order more than half.
    pairs = [(TIDY + PADDING, TANGLED)] * 6 + [(TIDY, TANGLED + PADDING)] * 6
    result = beats_size(_corpus(tmp_path, pairs))
    assert result.passed is True, result.summary
    assert "12 of 12 pairs" in result.summary and "6 for Tablets, 0 for size" in result.summary


def test_beats_size_does_not_claim_a_win_on_a_handful_of_pairs(tmp_path):
    # Two pairs' difference is what chance gives half the time.
    pairs = [(TIDY + PADDING, TANGLED)] * 2 + [(TIDY, TANGLED + PADDING)] * 2
    result = beats_size(_corpus(tmp_path, pairs))
    assert result.passed is None, result.summary
    assert "too few" in result.summary


def test_beats_size_fails_when_size_orders_the_pairs_better(tmp_path):
    # Here the "clean" tier is the tangled one, and the shorter.
    pairs = [(TANGLED, TIDY + PADDING)] * 6 + [(TIDY, TANGLED + PADDING)] * 2
    result = beats_size(_corpus(tmp_path, pairs))
    assert result.passed is False, result.summary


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


def test_removing_comments_keeps_the_program_and_the_layout():
    source = "def f(a):  # why\n    # a note\n    return '# not a comment'\n"
    stripped = without_comments(source)
    assert ast.dump(ast.parse(stripped)) == ast.dump(ast.parse(source))
    assert "why" not in stripped and "a note" not in stripped
    assert "# not a comment" in stripped
    assert len(stripped.splitlines()) == len(source.splitlines())


def test_helper_split_check_fails_without_folding(monkeypatch):
    # The check must have the power to catch what it is for: judge each
    # function alone and the split version looks better.
    assert helper_split().passed is True

    def each_alone(tree):
        return [
            FoldedFunction(name, ((name, node),), cognitive(node), cyclomatic(node))
            for name, node in top_level_defs(tree)
        ]

    monkeypatch.setattr(c12_cognitive_complexity, "folded_functions", each_alone)
    result = helper_split()
    assert result.passed is False, result.summary


COMMENTED = TANGLED + "\n\ndef noted(x):\n" + "    # a note\n" * 20 + "    return x\n"


def test_comments_and_layout_carry_no_weight(tmp_path):
    # Function mass counts statements, so twenty comment lines weigh nothing.
    result = reformat_invariance(_corpus(tmp_path, [(COMMENTED, COMMENTED)]))
    assert result.passed is True, result.summary
    assert [row[0] for row in result.rows] == [
        "comments removed",
        "re-printed from the AST",
        "a blank line before every statement",
        "a comment before every statement",
    ]


def test_the_layout_transforms_leave_the_program_alone():
    source = "@decorated\ndef f(a):\n    if a: return 1\n    x = \"\"\"\n    text\n    \"\"\"; y = 2\n    return x\n"
    for transform in checks.TRANSFORMS.values():
        assert ast.dump(ast.parse(transform(source))) == ast.dump(ast.parse(source))
    # def, if, x and the last return begin a line; `return 1` and `y` do not
    assert checks.TRANSFORMS["a comment before every statement"](source).count("# ") == 4


def test_reformat_invariance_fails_when_a_transform_moves_a_share(tmp_path, monkeypatch):
    # The check must be able to fail: a "transform" that drops the tidy
    # function leaves only flagged mass.
    monkeypatch.setattr(checks, "TRANSFORMS", {"half removed": lambda source: TANGLED})
    result = reformat_invariance(_corpus(tmp_path, [(TANGLED + "\n\n" + TIDY, TANGLED)]))
    assert result.passed is False, result.summary
    assert "1 of 2 files over" in result.rows[0][2]


def test_reformat_invariance_passes_when_nothing_moves(tmp_path):
    result = reformat_invariance(_corpus(tmp_path, [(TIDY, TANGLED)]))
    assert result.passed is True, result.summary
    assert "over 2 files" in result.summary


def test_reformat_invariance_does_not_pass_on_nothing(tmp_path):
    assert reformat_invariance(tmp_path).passed is False
    assert reformat_invariance(_corpus(tmp_path, [("\n", "\n\n")])).passed is False


def test_a_check_that_raises_is_a_failure_and_the_rest_still_report():
    def broken_check():
        raise SyntaxError("bad file")

    def fine():
        return CheckResult("Fine", True, "ok")

    crashed, reported = run_checks([broken_check, fine])
    assert (crashed.name, crashed.passed) == ("Broken check", False)
    assert "SyntaxError" in crashed.summary and "bad file" in crashed.summary
    assert reported.passed is True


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


def test_a_pipe_in_a_cell_does_not_break_the_table():
    report = render_report([CheckResult("Odd", True, "a | b", rows=[("x|y", "1")])])
    assert "| Odd | PASS | a \\| b |" in report
    assert "| x\\|y | 1 |" in report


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


def test_reformat_invariance_leaves_out_the_commandments_that_judge_comments(tmp_path):
    # The transforms delete comments: a flagged comment that disappears is a
    # real change, and must not be reported as sensitivity to layout.
    noisy = TIDY + "\n\n# TODO: tidy\n# ---------------\nX = 1\n"
    result = reformat_invariance(_corpus(tmp_path, [(noisy, noisy)]))
    assert result.passed is True, result.summary


def test_every_injected_smell_is_seen_by_its_own_tablet_and_no_other():
    result = injection()
    assert result.passed is True, (result.summary, result.rows)
    assert [row[0] for row in result.rows] == list(checks.INJECTIONS)


def _injection_fixtures(tmp_path, **replaced):
    for path in checks.INJECTION.iterdir():
        text = replaced.get(path.stem, path.read_text(encoding="utf-8"))
        (tmp_path / path.name).write_text(text, encoding="utf-8")
    return tmp_path


def test_injection_fails_when_a_tablet_does_not_see_its_smell(tmp_path):
    harmless = "def tidy(lines: list[Line]) -> int:\n    return len(lines)\n"
    result = injection(_injection_fixtures(tmp_path, dead_code=harmless))
    assert result.passed is False
    assert "failing: dead code" in result.summary


def test_injection_fails_when_a_smell_moves_another_tablet(tmp_path):
    # The "clone" also swallows a failure: ErrorHandling moves too.
    both = (checks.INJECTION / "clone.py").read_text(encoding="utf-8") + "\n\n" + (
        checks.INJECTION / "swallowed_failure.py"
    ).read_text(encoding="utf-8")
    result = injection(_injection_fixtures(tmp_path, clone=both))
    assert result.passed is False
    assert "failing: a clone" in result.summary
    clone_row = result.rows[0]
    assert clone_row[1].startswith("Duplication 100.0 to ") and "(ErrorHandling)" in clone_row[2]


def test_the_injection_base_is_clean_on_tests_only_with_its_test(tmp_path):
    # Without a test, every module is untested and Tests reads 0.
    result = injection(_injection_fixtures(tmp_path, test_billing=""))
    assert result.passed is False
    assert "not clean: Tests" in result.summary


def test_injection_needs_a_clean_base(tmp_path):
    dirty = (checks.INJECTION / "base.py").read_text(encoding="utf-8") + "\n\n" + (
        checks.INJECTION / "dead_code.py"
    ).read_text(encoding="utf-8")
    result = injection(_injection_fixtures(tmp_path, base=dirty))
    assert result.passed is False
    assert "not clean: Hygiene" in result.summary


IDIOM_FIXTURES = {
    "django_model.py", "django_admin.py", "drf_serializer.py", "pydantic_model.py",
    "fastapi_router.py", "flask_blueprint.py", "sqlalchemy_models.py", "click_cli.py",
    "conftest.py", "dataclass_enum.py", "protocol.py", "abc_subclasses.py",
    "exception_hierarchy.py", "typed_dict.py",
}


def test_framework_idioms_have_no_module_design_violation():
    # A Django model with Meta, a FastAPI router, a click group: flagging how
    # a framework's own documentation writes code would charge every user
    # of the framework for following it.
    result = idioms()
    assert {row[0] for row in result.rows} == IDIOM_FIXTURES
    assert result.passed is True, (result.summary, result.rows)


def test_idioms_fails_and_names_a_flagged_fixture(tmp_path):
    (tmp_path / "clean.py").write_text("class Error(Exception):\n    pass\n", encoding="utf-8")
    shallow = "def get_name(user):\n    return user.name\n\ndef get_email(user):\n    return user.email\n"
    (tmp_path / "shallow.py").write_text(shallow, encoding="utf-8")
    result = idioms(tmp_path)
    assert result.passed is False
    assert "flagged: shallow.py" in result.summary
    rows = dict((row[0], row[1]) for row in result.rows)
    assert rows["clean.py"] == "no ModuleDesign Violation"
    assert "#1 shallow_module" in rows["shallow.py"]


def test_idioms_does_not_pass_on_nothing(tmp_path):
    assert idioms(tmp_path).passed is False
