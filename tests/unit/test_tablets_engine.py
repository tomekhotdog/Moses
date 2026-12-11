"""The Complexity Tablet, end to end: detector -> FlaggedShare -> Verdict."""

from __future__ import annotations

import io

from rich.console import Console

from moses.commandments.c11_small_functions import SmallFunctions
from moses.engine import run
from moses.report.terminal import render_terminal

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
    assert _complexity(verdict).status == "not_measured"
    out = io.StringIO()
    render_terminal(verdict, Console(file=out, width=120))
    assert "#11 (error)" in out.getvalue()


def test_terminal_report_shows_the_tablet(tmp_path):
    verdict = run(_write(tmp_path, {"pkg/a.py": LONG + "\n\n" + SHORT}))
    out = io.StringIO()
    render_terminal(verdict, Console(file=out, width=120))
    assert "Complexity" in out.getvalue()
