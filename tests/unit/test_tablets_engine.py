"""The Complexity Tablet, end to end: detector -> FlaggedShare -> Verdict."""

from __future__ import annotations

import io
from dataclasses import replace

from rich.console import Console

from moses.commandments import ALL_COMMANDMENTS
from moses.commandments.c11_small_functions import SmallFunctions
from moses.config import Config
from moses.engine import run
from moses.report.terminal import render_terminal
from moses.tablets import tablet_of

LONG = "def long_one():\n" + "".join(f"    x{i} = {i}\n" for i in range(60)) + "    return x0\n"
SHORT = "def short():\n    return 1\n"


def _write(root, files):
    for relpath, text in files.items():
        path = root / relpath
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return root


def _complexity(verdict):
    (tablet,) = [t for t in verdict.tablets if t.name == "Complexity"]
    return tablet


def test_a_long_function_is_flagged_with_its_whole_span(make_codebase):
    codebase = make_codebase({"pkg/a.py": LONG + "\n\n" + SHORT})
    found = SmallFunctions().detect(codebase, SmallFunctions.RuleConfig())
    assert [(v.symbol, v.line, v.end_line, v.reason) for v in found] == [
        ("long_one", 1, 62, "over_length")
    ]


def test_a_codebase_without_functions_is_not_measured(make_codebase):
    codebase = make_codebase({"a.py": "X = 1\n"})
    assert SmallFunctions().detect(codebase, SmallFunctions.RuleConfig()) is None


def test_verdict_carries_the_complexity_tablet(tmp_path):
    verdict = run(_write(tmp_path, {"pkg/a.py": LONG + "\n\n" + SHORT}))
    tablet = _complexity(verdict)
    assert tablet.status == "measured"
    assert 0.0 < tablet.flagged_share < 1.0
    assert 0.0 < tablet.score < 100.0
    assert all(v.fingerprint for v in verdict.violations)
    payload = verdict.to_dict()["v3"]
    assert payload["tablets"][0]["name"] == "Complexity"
    assert payload["violations"][0]["symbol"] == "long_one"


def test_test_files_never_enter_a_source_tablet(tmp_path):
    # Adding tests must neither dilute nor pollute a source Tablet.
    before = _complexity(run(_write(tmp_path, {"pkg/a.py": LONG + "\n\n" + SHORT})))
    trivial = "".join(f"def test_{i}():\n    assert True\n\n" for i in range(200))
    _write(tmp_path, {"tests/test_a.py": trivial, "tests/test_b.py": LONG.replace("long_one", "test_long")})
    after = _complexity(run(tmp_path))
    assert after.flagged_share == before.flagged_share


def test_a_raising_detector_is_isolated(tmp_path, monkeypatch):
    def boom(self, codebase, config):
        raise RuntimeError("boom")

    monkeypatch.setattr(SmallFunctions, "detect", boom)
    verdict = run(_write(tmp_path, {"pkg/a.py": LONG}))
    rows = {c["number"]: c for t in verdict.tablets for c in t.commandments}
    assert rows[11]["status"] == "error"
    assert rows[11]["error"] == "RuntimeError: boom"
    assert rows[11]["violation_count"] == 0
    assert not [v for v in verdict.violations if v.commandment == 11]
    out = io.StringIO()
    render_terminal(verdict, Console(file=out, width=120))
    assert "#11 (error)" in out.getvalue()


def test_a_tablet_none_of_whose_detectors_could_run_is_an_error(tmp_path, monkeypatch):
    # No score is better than a perfect score computed from nothing.
    def boom(self, codebase, config):
        raise RuntimeError("boom")

    for commandment in ALL_COMMANDMENTS:
        if commandment.number in tablet_of(11).commandments:
            monkeypatch.setattr(type(commandment), "detect", boom)
    tablet = _complexity(run(_write(tmp_path, {"pkg/a.py": LONG})))
    assert (tablet.status, tablet.flagged_share, tablet.score) == ("error", None, None)


def test_the_detector_flags_on_the_statement_budget(make_codebase):
    codebase = make_codebase({"pkg/a.py": LONG})  # 62 statements
    lenient = SmallFunctions.RuleConfig(statement_budget=62)
    strict = SmallFunctions.RuleConfig(statement_budget=61)
    assert SmallFunctions().detect(codebase, lenient) == []
    (violation,) = SmallFunctions().detect(codebase, strict)
    assert violation.detail == {"statements": 62}


def test_a_function_is_long_by_its_statements_not_by_its_layout(make_codebase):
    # Thirty lines of signature and thirty of comments are not a long function;
    # fastapi has 77 functions over 50 lines that are under 15 statements.
    parameters = "".join(f"    p{i}: int = {i},\n" for i in range(30))
    notes = "".join(f"    # note {i}\n" for i in range(30))
    source = f"def wide(\n{parameters}):\n{notes}    return p0\n"
    codebase = make_codebase({"pkg/a.py": source})
    assert SmallFunctions().detect(codebase, SmallFunctions.RuleConfig()) == []


def test_clean_code_is_measured_and_scores_full_marks(tmp_path):
    tablet = _complexity(run(_write(tmp_path, {"pkg/a.py": SHORT})))
    assert (tablet.status, tablet.flagged_share, tablet.score) == ("measured", 0.0, 100.0)


def test_a_tree_with_only_tests_has_no_complexity_to_measure(tmp_path):
    tablet = _complexity(run(_write(tmp_path, {"tests/test_a.py": LONG.replace("long_one", "test_long")})))
    assert (tablet.status, tablet.score) == ("not_measured", None)


def test_a_tablet_with_every_commandment_disabled_is_left_out(tmp_path):
    config = Config().with_overrides(disable=list(tablet_of(11).commandments))
    verdict = run(_write(tmp_path, {"pkg/a.py": LONG}), config)
    assert [t for t in verdict.tablets if t.name == "Complexity"] == []


def test_a_verdict_without_tablets_keeps_the_v2_shape(tmp_path):
    verdict = run(_write(tmp_path, {"pkg/a.py": SHORT}))
    assert "v3" in verdict.to_dict()
    assert "v3" not in replace(verdict, tablets=[]).to_dict()


def test_a_long_closure_and_its_holder_are_charged_once(tmp_path):
    body = "".join(f"        y{i} = {i}\n" for i in range(60))
    source = "def outer():\n    def inner():\n" + body + "        return y0\n    return inner\n"
    verdict = run(_write(tmp_path, {"pkg/a.py": source + "\n\n" + SHORT}))
    assert sorted(v.symbol for v in verdict.violations if v.commandment == 11) == ["outer", "outer.inner"]
    assert 0.0 < _complexity(verdict).flagged_share < 1.0


def test_terminal_report_shows_the_tablet(tmp_path):
    verdict = run(_write(tmp_path, {"pkg/a.py": LONG + "\n\n" + SHORT}))
    out = io.StringIO()
    render_terminal(verdict, Console(file=out, width=120))
    assert "Complexity" in out.getvalue()
