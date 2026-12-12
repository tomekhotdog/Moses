"""The ValiditySuite's own machinery: a wrong accuracy function or a transform
that changes the program would make every later finding meaningless."""

from __future__ import annotations

import ast
import json
import math
import re

import pytest

from evals.validity import __main__ as validity_main
from evals.validity import checks
from evals.validity.checks import (
    CheckResult,
    beats_size,
    convergent,
    helper_split,
    idioms,
    injection,
    reformat_invariance,
    reformatted,
    render_report,
    run_checks,
    sign_test,
    spearman,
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
    assert "12 of 12 pairs" in result.summary and "6 for the Score, 0 for size" in result.summary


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


def _metrics(tmp_path, tablets, statements=1000, commandments=None):
    """metrics.json of one repository per row of ``tablets`` (name -> share)."""
    entries = [
        {
            "name": f"r{index:02d}",
            "sha": f"{index:040d}",
            "statements": statements,
            "tablets": shares,
            "commandments": commandments or {"11": 0.1},
        }
        for index, shares in enumerate(tablets)
    ]
    path = tmp_path / "metrics.json"
    path.write_text(json.dumps(entries), encoding="utf-8")
    return path


def test_spread_fails_a_tablet_whose_middle_repositories_are_a_few_violations_apart(tmp_path):
    # A Tablet's score is a repository's rank among the Benchmark's shares.
    # When the q1 and q3 repositories differ by a handful of statements, a
    # few Violations carry a repository across half the Benchmark.
    shares = [index / 1000 for index in range(20)]  # q1-q3 width 0.0095: 9.5 of 1000 statements
    result = spread(_metrics(tmp_path, [{"Hygiene": s, "Tests": 10 * s} for s in shares]))
    assert result.passed is False
    assert "under 20 statements: Hygiene;" in result.summary
    assert any(row[0] == "Hygiene" and "9.5 statements" in row[2] for row in result.rows)


def test_spread_passes_when_the_middle_repositories_are_many_violations_apart(tmp_path):
    shares = [index / 100 for index in range(20)]  # width 0.095: 95 of 1000 statements
    # A Commandment firing in every repository is a common smell, not a defect.
    assert spread(_metrics(tmp_path, [{"Hygiene": s} for s in shares])).passed is True


def test_spread_reads_the_width_in_statements_of_a_median_sized_repository(tmp_path):
    # The same shares are 10x as many Violations apart in 10x the code.
    shares = [index / 1000 for index in range(20)]
    result = spread(_metrics(tmp_path, [{"Hygiene": s} for s in shares], statements=10_000))
    assert result.passed is True


def test_spread_reports_a_commandment_s_shares_and_where_it_fires(tmp_path):
    path = _metrics(tmp_path, [{"Hygiene": index / 100} for index in range(20)], commandments={"7": 0.0, "34": 0.2})
    rows = {row[0]: row for row in spread(path).rows}
    assert rows["#7"][1:] == ("fires in 0 of 20", "FlaggedShare min 0.000, median 0.000, max 0.000")
    assert rows["#34"][1] == "fires in 20 of 20"


def test_spread_cannot_decide_on_a_few_repositories_or_without_their_size(tmp_path):
    assert spread(_metrics(tmp_path, [{"Hygiene": 0.0}, {"Hygiene": 0.5}])).passed is None
    unsized = _metrics(tmp_path, [{"Hygiene": index / 100} for index in range(20)])
    entries = json.loads(unsized.read_text(encoding="utf-8"))
    del entries[3]["statements"]
    unsized.write_text(json.dumps(entries), encoding="utf-8")
    result = spread(unsized)
    assert result.passed is False and "statements" in result.summary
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
        CheckResult("Beats size", True, "0.96 vs 0.88", rows=[("Score", "0.96")]),
        CheckResult("Spread", None, "seed Benchmark", rows=[("#12", "5 of 5", "0.4 to 0.7")]),
    ])
    lines = report.splitlines()
    for heading, data_row in [
        ("## Beats size", "| Score | 0.96 |"),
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


def test_spearman_is_the_correlation_of_ranks_with_ties_sharing_their_average():
    assert spearman([1, 2, 3, 4], [10, 40, 90, 160]) == pytest.approx(1.0)  # any increasing relation
    assert spearman([1, 2, 3, 4], [4, 3, 2, 1]) == pytest.approx(-1.0)
    # ranks 1.5, 1.5, 3, 5, 5, 5: giving ties the first or last rank would not
    assert spearman([1, 1, 2, 3, 3, 3], [1, 2, 3, 4, 5, 6]) == pytest.approx(math.sqrt(6 / 7))
    assert spearman([1, 1, 1], [1, 2, 3]) is None  # a constant orders nothing


def _scb(tmp_path, metrics_path, erosion, clones, failures=None):
    """scb.json read on the same commits as ``metrics_path``."""
    entries = json.loads(metrics_path.read_text(encoding="utf-8"))
    table = {
        "tool": "scb-check==0.2.0",
        "repositories": {
            entry["name"]: {
                "sha": entry["sha"],
                "path": "pkg",
                "erosion": e,
                "cog_erosion": e,
                "clone_loc": c,
                "total_loc": 1000,
            }
            for entry, e, c in zip(entries, erosion, clones)
        },
        "failures": failures or {},
    }
    path = tmp_path / "scb.json"
    path.write_text(json.dumps(table), encoding="utf-8")
    return path


TWENTY = [index / 20 for index in range(20)]


def _benchmark(tmp_path, count=20):
    return _metrics(
        tmp_path, [{"Complexity": share, "Duplication": share / 10} for share in TWENTY[:count]]
    )


def test_convergent_passes_when_scb_check_orders_the_benchmark_as_moses_does(tmp_path):
    metrics = _benchmark(tmp_path)
    erosion = [0.2 + share**2 for share in TWENTY]  # same order, another scale
    clones = [int(300 * share) for share in TWENTY]
    result = convergent(metrics, _scb(tmp_path, metrics, erosion, clones))
    assert result.passed is True, result.summary
    assert "Complexity vs erosion 1.00" in result.summary


def test_convergent_fails_when_scb_check_disagrees_on_either_tablet(tmp_path):
    metrics = _benchmark(tmp_path)
    clones = [int(300 * share) for share in TWENTY]
    reversed_erosion = [1 - share for share in TWENTY]
    result = convergent(metrics, _scb(tmp_path, metrics, reversed_erosion, clones))
    assert result.passed is False and "Complexity vs erosion -1.00" in result.summary
    shuffled = [int(300 * share) for share in TWENTY[::2] + TWENTY[1::2]]
    result = convergent(metrics, _scb(tmp_path, metrics, TWENTY, shuffled))
    assert result.passed is False and "Duplication vs clone ratio 0.5" in result.summary


def test_convergent_compares_only_readings_of_the_judged_commit_and_names_the_rest(tmp_path):
    metrics = _benchmark(tmp_path)
    scb_path = _scb(tmp_path, metrics, TWENTY, [int(300 * share) for share in TWENTY], {"gone": "exit 2: boom"})
    table = json.loads(scb_path.read_text(encoding="utf-8"))
    table["repositories"]["r05"]["sha"] = "f" * 40  # read on another commit
    scb_path.write_text(json.dumps(table), encoding="utf-8")
    result = convergent(metrics, scb_path)
    assert result.passed is None  # 19 repositories: too few to decide
    assert "19 repositories" in result.summary
    assert "gone (exit 2: boom)" in result.summary and "r05 (read on another commit)" in result.summary


def test_convergent_decides_on_the_pairs_each_gated_comparison_used(tmp_path):
    # 20 repositories are paired, but two have no clone ratio (no lines read),
    # so Duplication is compared over 18: too few to decide, however well
    # the 18 agree.
    metrics = _benchmark(tmp_path)
    scb_path = _scb(tmp_path, metrics, TWENTY, [int(300 * share) for share in TWENTY])
    table = json.loads(scb_path.read_text(encoding="utf-8"))
    for name in ("r03", "r07"):
        table["repositories"][name]["total_loc"] = 0
    scb_path.write_text(json.dumps(table), encoding="utf-8")
    result = convergent(metrics, scb_path)
    assert result.passed is None, result.summary
    assert "under 20: indicative only" in result.summary
    (row,) = [row for row in result.rows if row[0] == "Duplication vs clone ratio"]
    assert row[1].endswith("over 18")


def test_convergent_cannot_decide_without_readings(tmp_path):
    result = convergent(_benchmark(tmp_path), tmp_path / "missing.json")
    assert result.passed is None and "evals.benchmark.scb" in result.summary


def test_convergent_names_the_repositories_it_disagrees_on_most(tmp_path):
    metrics = _benchmark(tmp_path)
    erosion = list(TWENTY)
    erosion[0], erosion[19] = erosion[19], erosion[0]  # r00 and r19 swapped
    result = convergent(metrics, _scb(tmp_path, metrics, erosion, [int(300 * s) for s in TWENTY]))
    (row,) = [row for row in result.rows if row[0] == "Complexity vs erosion"]
    assert row[3].startswith("largest rank gaps (Moses vs scb-check): r00 (0.000 vs 0.950), r19 (0.950 vs 0.000)")


def _main_with(monkeypatch, tmp_path, results_by_check, gated):
    checks_ = [
        (lambda result=result: result) for result in results_by_check
    ]
    monkeypatch.setattr(checks, "ALL_CHECKS", tuple(checks_))
    monkeypatch.setattr(checks, "GATED", tuple(checks_[index] for index in gated))
    monkeypatch.setattr(validity_main, "REPORT", tmp_path / "report.md")


def test_the_gate_fails_when_a_gated_criterion_does_not_pass(monkeypatch, tmp_path):
    results = [CheckResult("Kept", True, "ok"), CheckResult("Broken", False, "no")]
    _main_with(monkeypatch, tmp_path, results, gated=[0, 1])
    assert validity_main.main(["--gate"]) == 1
    assert validity_main.main([]) == 0  # without --gate the suite only reports


def test_the_gate_ignores_a_criterion_it_does_not_hold(monkeypatch, tmp_path):
    results = [CheckResult("Kept", True, "ok"), CheckResult("Undecided", False, "p = 0.25")]
    _main_with(monkeypatch, tmp_path, results, gated=[0])
    assert validity_main.main(["--gate"]) == 0
    assert "gated: Kept" in (tmp_path / "report.md").read_text(encoding="utf-8")


def test_a_gated_criterion_that_cannot_decide_or_crashes_fails_the_gate(monkeypatch, tmp_path):
    # A gate that lets through what it could not check guards nothing.
    _main_with(monkeypatch, tmp_path, [CheckResult("Spread", None, "no metrics")], gated=[0])
    assert validity_main.main(["--gate"]) == 1

    def broken():
        raise OSError("gone")

    monkeypatch.setattr(checks, "ALL_CHECKS", (broken,))
    monkeypatch.setattr(checks, "GATED", (broken,))
    assert validity_main.main(["--gate"]) == 1
