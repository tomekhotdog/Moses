"""The terminal and HTML reports read a schema-2 Verdict: the Score, the
seven Tablets, Hotspots and the worst Violations."""

from __future__ import annotations

import io

from rich.console import Console

from moses.engine import run
from moses.models import TabletResult, Verdict, Violation
from moses.report import worst_commandments, worst_violations
from moses.report.html import render_html
from moses.report.terminal import render_terminal
from moses.tablets import TABLETS


def _terminal(verdict) -> str:
    out = io.StringIO()
    render_terminal(verdict, Console(file=out, width=160))
    return out.getvalue()


def test_the_terminal_shows_the_score_the_tablets_hotspots_and_violations(fixtures_dir):
    verdict = run(fixtures_dir / "bad_example")
    out = _terminal(verdict)
    assert f"Score {verdict.score:.1f}/100" in out and f"Grade {verdict.grade}" in out
    for tablet in TABLETS:
        assert tablet.name in out
    assert "Hotspots" in out and "bad.py" in out
    assert f"Worst Violations (15 of {len(verdict.violations)})" in out
    assert "#25 No magic numbers" in out  # a Tablet's worst Commandments
    assert "Weight" not in out and " W " not in out


def test_the_html_report_shows_every_tablet_with_its_commandments(fixtures_dir):
    verdict = run(fixtures_dir / "bad_example")
    html = render_html(verdict)
    for tablet in verdict.tablets:
        assert f"{tablet.name.upper()} · {tablet.score:.1f}" in html
    assert "No magic numbers" in html and "Replace magic numbers with named constants." in html
    assert "bad.py" in html


def test_a_verdict_with_nothing_measured_renders(tmp_path):
    verdict = run(tmp_path)
    assert verdict.score is None
    assert "nothing measured" in _terminal(verdict)
    assert "—" in render_html(verdict)


def _violation(number: int, line: int, end_line: int | None = None) -> Violation:
    return Violation(number, "r", "a.py", line, end_line or line)


def _row(number: int, score: float) -> dict:
    return {"number": number, "name": "", "status": "measured", "score": score, "flagged_share": 0.1,
            "violation_count": 1}


def test_worst_violations_come_from_the_worst_commandments_widest_first():
    found = [_violation(25, n) for n in range(1, 10)] + [_violation(11, 1, 30), _violation(11, 40, 45)]
    tablets = [TabletResult("Clarity", commandments=[_row(25, 10.0)]),
               TabletResult("Complexity", commandments=[_row(11, 20.0)])]
    verdict = Verdict(score=50.0, grade="C", tablets=tablets, violations=found)
    # Three of the worst rule, then the other rule's, widest first, then the rest.
    assert [(v.commandment, v.line) for v in worst_violations(verdict, limit=6)] == [
        (25, 1), (25, 2), (25, 3), (11, 1), (11, 40), (25, 4)
    ]


def test_a_suppressed_violation_is_not_among_the_worst():
    verdict = Verdict(score=50.0, grade="C", violations=[Violation(25, "r", "a.py", 1, 1, suppressed=True)])
    assert worst_violations(verdict, limit=5) == []


def test_a_tests_tablet_with_no_test_file_found_says_so(tmp_path):
    # A Tests score of 0 reads as "untested"; when Moses found no test file
    # at all, the likelier story is that the tests live outside the judged
    # path and the project has not declared them.
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "a.py").write_text("def f(x):\n    return x\n", encoding="utf-8")
    untested = run(tmp_path / "pkg")
    assert "no test file found" in _terminal(untested)
    assert "no test file found" in render_html(untested)

    (tmp_path / "pkg" / "test_a.py").write_text("from a import f\n\n\ndef test_f():\n    assert f(1)\n")
    tested = run(tmp_path / "pkg")
    assert "no test file found" not in _terminal(tested)
    assert "no test file found" not in render_html(tested)


def test_a_commandment_whose_violations_are_all_suppressed_is_not_among_the_worst():
    # Listing it would point the reader at a rule the Score no longer charges.
    rows = [_row(18, 100.0) | {"suppressed_count": 1}, _row(6, 40.0) | {"suppressed_count": 0}]
    assert [row["number"] for row in worst_commandments(TabletResult("ErrorHandling", commandments=rows))] == [6]
