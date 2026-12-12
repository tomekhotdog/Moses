"""CLI integration: judge, prompt, version, JSON/HTML output, exit codes."""

from __future__ import annotations

import json

import pytest
from click.testing import CliRunner

from moses import engine
from moses.cli import main


@pytest.fixture
def fixtures_dir(fixtures_dir, tmp_path_factory):
    """The fixtures copied outside this repository: the command line reads
    the configuration of the project it judges, and this repository's
    declares everything under `tests/` a test."""
    import shutil

    copy = tmp_path_factory.mktemp("fixtures") / "fixtures"
    shutil.copytree(fixtures_dir, copy)
    return copy


def test_version():
    result = CliRunner().invoke(main, ["--version"])
    assert result.exit_code == 0
    assert "0.1.0" in result.output


def test_judge_good_exits_zero(fixtures_dir):
    result = CliRunner().invoke(main, ["judge", str(fixtures_dir / "good_example"), "--quiet"])
    # Good fixture earns an A/B/C → exit 0.
    assert result.exit_code == 0


def test_judge_writes_json(tmp_path, fixtures_dir):
    out = tmp_path / "verdict.json"
    result = CliRunner().invoke(
        main,
        ["judge", str(fixtures_dir / "bad_example"), "--quiet", "--json", str(out)],
    )
    data = json.loads(out.read_text())
    assert data["grade"] == "F" and result.exit_code == 2  # an F fails the run hardest
    assert data["schema_version"] == 2
    assert 0 <= data["score"] <= 100
    assert data["grade"] in {"A", "B", "C", "D", "E", "F"}
    assert len(data["tablets"]) == 7
    assert any(c["number"] == 3 for c in data["commandments"])
    assert data["violations"] and all(v["fingerprint"] for v in data["violations"])


def test_judge_of_nothing_measured_exits_2_with_a_null_score(tmp_path):
    # No Python file, no Score: a CI gate must not read "nothing judged" as a pass.
    (tmp_path / "empty").mkdir()
    out = tmp_path / "verdict.json"
    result = CliRunner().invoke(main, ["judge", str(tmp_path / "empty"), "--quiet", "--json", str(out)])
    assert result.exit_code == 2
    data = json.loads(out.read_text())
    assert data["score"] is None and data["grade"] is None


@pytest.mark.parametrize(
    ("grade", "exit_code"),
    [("A", 0), ("B", 0), ("C", 0), ("D", 1), ("E", 1), ("F", 2)],
)
def test_judge_exit_code_follows_the_grade(monkeypatch, fixtures_dir, grade, exit_code):
    # CI gates on the exit code: A-C pass, D-E fail, F fails hardest.
    monkeypatch.setattr(engine, "grade_for", lambda score: grade)
    result = CliRunner().invoke(main, ["judge", str(fixtures_dir / "good_example"), "--quiet"])
    assert result.exit_code == exit_code


def test_judge_writes_html(tmp_path, fixtures_dir):
    out = tmp_path / "report.html"
    CliRunner().invoke(
        main,
        ["judge", str(fixtures_dir / "bad_example"), "--quiet", "--html", str(out)],
    )
    html = out.read_text()
    assert "<html" in html.lower()
    assert "Score" in html
    for tablet in ("COMPLEXITY", "DUPLICATION", "ERRORHANDLING", "MODULEDESIGN", "CLARITY", "HYGIENE", "TESTS"):
        assert tablet in html
    assert "HOTSPOTS" in html and "WORST VIOLATIONS" in html


def test_judge_disable_changes_score(tmp_path, fixtures_dir):
    base = tmp_path / "a.json"
    disabled = tmp_path / "b.json"
    CliRunner().invoke(main, ["judge", str(fixtures_dir / "bad_example"), "--quiet", "--json", str(base)])
    CliRunner().invoke(
        main,
        ["judge", str(fixtures_dir / "bad_example"), "--quiet", "--disable", "16", "--json", str(disabled)],
    )
    a = json.loads(base.read_text())["score"]
    b = json.loads(disabled.read_text())["score"]
    # Disabling a failing rule must move the Score (and not by padding 100s).
    assert a != b


def test_prompt_renders_brief():
    result = CliRunner().invoke(main, ["prompt", "3"])
    assert result.exit_code == 0
    assert "pass-through" in result.output.lower()


def test_prompt_targets_the_commandment_violations_in_a_tree(fixtures_dir):
    result = CliRunner().invoke(main, ["prompt", "25", str(fixtures_dir / "bad_example")])
    assert result.exit_code == 0
    assert "## In this Codebase" in result.output
    assert "Tablet Clarity" in result.output
    assert "bad.py:14 magic_number (process_everything)" in result.output
    assert "more" in result.output  # listed up to a limit, the rest counted


def test_prompt_for_a_rule_not_run_says_so(fixtures_dir):
    result = CliRunner().invoke(main, ["prompt", "20", str(fixtures_dir / "bad_example")])
    assert result.exit_code == 0
    assert "Not run" in result.output


def test_prompt_unknown_falls_back():
    result = CliRunner().invoke(main, ["prompt", "9"])
    assert result.exit_code == 0
    assert "Commandment 9" in result.output


def test_build_history_stratum_smoke(tmp_path):
    # The tar/git-archive pipeline is otherwise never exercised in CI.
    import subprocess
    import sys

    proc = subprocess.run(
        [sys.executable, "-m", "evals.build_history_stratum",
         "--tags", "HEAD", "--out", str(tmp_path)],
        capture_output=True, text=True, cwd=".",
    )
    assert proc.returncode == 0, proc.stderr
    snap = tmp_path / "moses_HEAD" / "snapshot"
    assert (tmp_path / "moses_HEAD" / "problem.md").exists()
    assert any(snap.rglob("*.py"))
