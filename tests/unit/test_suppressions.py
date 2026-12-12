"""Suppressions: ``# moses: ignore[CNN]`` takes one Violation out of the Score,
never out of the Verdict or the strict Score.

A suppression is a claim made by the code's author against the judge. It is
honoured only where it is precise (it names the Commandment, and sits on the
Violation's first line, alone on the line above, or alone above the
decorators of the definition the Span begins at), it is counted, and one
that no longer suppresses anything is reported so that it cannot outlive the
code it excused."""

from __future__ import annotations

import io
import textwrap

from rich.console import Console

from moses.config import Config
from moses.engine import run
from moses.report.html import render_html
from moses.report.terminal import render_terminal

# One magic number (#25, Clarity) in a function whose ``def`` line carries
# #1 and #27, and a swallowed failure (#18) in another.
PRICE = """\
def price(amount):
    return amount * 1.17 + 42
"""


def _judge(tmp_path, source: str, config: Config | None = None):
    (tmp_path / "pkg").mkdir(exist_ok=True)
    (tmp_path / "pkg" / "a.py").write_text(textwrap.dedent(source), encoding="utf-8")
    return run(tmp_path, config)


def _of(verdict, number: int):
    return [v for v in verdict.violations if v.commandment == number]


def _row(verdict, number: int) -> dict:
    return next(row for row in verdict.commandments if row["number"] == number)


def _tablet(verdict, name: str):
    return next(t for t in verdict.tablets if t.name == name)


def test_a_suppression_on_the_spans_first_line_suppresses_it(tmp_path):
    verdict = _judge(tmp_path, PRICE.replace("+ 42", "+ 42  # moses: ignore[C25]"))
    (magic,) = _of(verdict, 25)
    assert magic.suppressed  # still in the Verdict, flagged
    assert verdict.suppressions == {"errors": [], "stale": [], "count": 1}


def test_a_suppression_alone_on_the_line_above_suppresses_it(tmp_path):
    source = PRICE.replace("    return", "    # moses: ignore[C25]\n    return")
    (magic,) = _of(_judge(tmp_path, source), 25)
    assert magic.suppressed


def test_a_trailing_comment_on_the_line_above_belongs_to_that_line(tmp_path):
    # ``x = 1  # moses: ignore[C25]`` speaks for ``x = 1`` only: were it to
    # reach the next line, one comment could excuse two statements.
    source = PRICE.replace("    return", "    rate = amount  # moses: ignore[C25]\n    return")
    verdict = _judge(tmp_path, source)
    (magic,) = _of(verdict, 25)
    assert not magic.suppressed
    assert verdict.suppressions["stale"] == [{"file": "pkg/a.py", "line": 2, "commandments": [25]}]


# A signature smell (#27, two primitive parameters) spans the ``def``
# statement, which begins at ``def``, not at its decorators.
DECORATED = """\
import functools


# moses: ignore[C27]
@functools.lru_cache
@functools.wraps(print)
def label(name: str, size: int, unit: str):
    return name * size + unit
"""


def test_a_suppression_above_a_functions_decorators_suppresses_its_def(tmp_path):
    # Above the decorators is where an author puts a comment about the
    # function; the line above ``def`` is between two decorators.
    verdict = _judge(tmp_path, DECORATED)
    (signature,) = _of(verdict, 27)
    assert signature.line == 7 and signature.suppressed
    assert verdict.suppressions["stale"] == []


def test_a_suppression_above_a_classs_decorator_suppresses_a_span_at_its_class_line(tmp_path):
    # #21 spans a whole incohesive class from its ``class`` line.
    source = """\
import functools


# moses: ignore[C21]
@functools.total_ordering
class Pair:
    def __init__(self, left, right):
        self.left = left
        self.right = right

    def lefty(self):
        return self.left * 2

    def righty(self):
        return self.right * 2
"""
    verdict = _judge(tmp_path, source)
    (incohesive,) = _of(verdict, 21)
    assert incohesive.line == 6 and incohesive.suppressed


def test_a_suppression_above_decorators_does_not_reach_past_other_code(tmp_path):
    # Only the decorators of one definition lie between the comment and the
    # Span: a statement in between keeps the comment to the line below it.
    source = DECORATED.replace("# moses: ignore[C27]\n", "# moses: ignore[C27]\nLIMIT = 3\n")
    verdict = _judge(tmp_path, source)
    (signature,) = _of(verdict, 27)
    assert not signature.suppressed
    assert verdict.suppressions["stale"] == [{"file": "pkg/a.py", "line": 4, "commandments": [27]}]


def test_one_comment_may_name_several_commandments(tmp_path):
    verdict = _judge(tmp_path, PRICE.replace("(amount):", "(amount):  # moses: ignore[C27, C1]"))
    assert _of(verdict, 27) and all(v.suppressed for v in _of(verdict, 27))
    assert _of(verdict, 1) and all(v.suppressed for v in _of(verdict, 1))
    assert not any(v.suppressed for v in _of(verdict, 25))
    assert verdict.suppressions["count"] == 2


def test_a_suppression_for_another_commandment_does_nothing_and_is_stale(tmp_path):
    verdict = _judge(tmp_path, PRICE.replace("+ 42", "+ 42  # moses: ignore[C18]"))
    assert not any(v.suppressed for v in verdict.violations)
    assert verdict.suppressions["stale"] == [{"file": "pkg/a.py", "line": 2, "commandments": [18]}]
    assert verdict.suppressions["count"] == 0


def test_a_hash_inside_a_string_is_not_a_suppression(tmp_path):
    # Only a comment token is a comment: a string that happens to say
    # "# moses: ignore[C25]" must not excuse the line it is on.
    source = PRICE.replace("+ 42", '+ 42 or "# moses: ignore[C25]"')
    verdict = _judge(tmp_path, source)
    assert _of(verdict, 25) and not any(v.suppressed for v in _of(verdict, 25))
    assert verdict.suppressions == {"errors": [], "stale": [], "count": 0}


def test_a_bare_ignore_is_an_error_not_a_blanket_suppression(tmp_path):
    # A suppression that names no Commandment would excuse whatever is found
    # on the line, today and after every future change: it is refused, loudly.
    verdict = _judge(tmp_path, PRICE.replace("+ 42", "+ 42  # moses: ignore"))
    assert not any(v.suppressed for v in verdict.violations)
    (error,) = verdict.suppressions["errors"]
    assert error["file"] == "pkg/a.py" and error["line"] == 2
    assert error["text"] == "# moses: ignore"
    assert "names no Commandment" in error["reason"]


def test_an_unknown_commandment_is_an_error_and_the_comment_suppresses_nothing(tmp_path):
    verdict = _judge(tmp_path, PRICE.replace("+ 42", "+ 42  # moses: ignore[C25, C99]"))
    assert not any(v.suppressed for v in verdict.violations)
    (error,) = verdict.suppressions["errors"]
    assert "C99" in error["reason"]
    assert verdict.suppressions["stale"] == []


def test_a_suppression_of_a_disabled_commandment_is_not_stale(tmp_path):
    # Whether it would suppress anything cannot be told: the rule did not run.
    source = PRICE.replace("+ 42", "+ 42  # moses: ignore[C25]")
    verdict = _judge(tmp_path, source, Config(disabled={25}))
    assert verdict.suppressions == {"errors": [], "stale": [], "count": 0}


def test_suppressing_lowers_the_share_and_the_strict_score_keeps_it(tmp_path):
    plain = _judge(tmp_path, PRICE)
    suppressed = _judge(tmp_path, PRICE.replace("+ 42", "+ 42  # moses: ignore[C25]"))
    assert _tablet(suppressed, "Clarity").flagged_share < _tablet(plain, "Clarity").flagged_share
    assert _row(suppressed, 25)["flagged_share"] == 0.0
    assert _row(suppressed, 25)["violation_count"] == 1  # still reported
    assert _row(suppressed, 25)["suppressed_count"] == 1
    assert _row(plain, 25)["suppressed_count"] == 0
    assert suppressed.score > plain.score
    assert suppressed.strict_score == plain.score == plain.strict_score
    assert _tablet(suppressed, "Clarity").strict_score == _tablet(plain, "Clarity").score


def test_the_verdict_json_carries_the_strict_score_and_the_suppressions(tmp_path):
    payload = _judge(tmp_path, PRICE.replace("+ 42", "+ 42  # moses: ignore")).to_dict()
    assert payload["strict_score"] == payload["score"]
    assert payload["suppressions"]["errors"][0]["line"] == 2
    assert [t["strict_score"] for t in payload["tablets"]] == [t["score"] for t in payload["tablets"]]


def _terminal(verdict) -> str:
    out = io.StringIO()
    render_terminal(verdict, Console(file=out, width=160))
    return out.getvalue()


def test_the_reports_show_the_strict_score_and_the_suppressions(tmp_path):
    source = PRICE.replace("+ 42", "+ 42  # moses: ignore[C25]") + "X = 1  # moses: ignore\n"
    verdict = _judge(tmp_path, source)
    strict = f"strict {verdict.strict_score:.1f}"
    out = _terminal(verdict)
    assert strict in out
    assert "1 suppressed" in out and "1 suppression error" in out and "pkg/a.py:3" in out
    html = render_html(verdict)
    assert strict in html and "SUPPRESSIONS" in html and "pkg/a.py:3" in html


def test_the_reports_say_nothing_of_suppressions_when_there_are_none(tmp_path):
    verdict = _judge(tmp_path, PRICE)
    assert "strict" not in _terminal(verdict)
    assert "SUPPRESSIONS" not in render_html(verdict)
