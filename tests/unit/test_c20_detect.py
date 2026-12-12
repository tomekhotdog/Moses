"""#20 Mutation: with --deep, every surviving mutant is a Violation spanning
the statement it mutated. mutmut is never run here: its output is mocked."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from moses.commandments import c20_mutation
from moses.commandments.c20_mutation import MutationKillRate, RuleConfig, surviving_mutants
from moses.config import Config
from moses.engine import run

SOURCE = """\
def total(order):
    price = (
        order.price
        * order.quantity
    )
    return price if order.valid else 0


def untouched():
    return 1
"""

TEST = "from pkg.mod import total\n\n\ndef test_total():\n    assert total\n"


def _junit(*mutants: tuple[str, int, str | None]) -> str:
    """mutmut 2's ``junitxml`` report: a testcase per mutant, with a
    ``failure`` when the mutant survived."""
    cases = []
    for number, (file, line, outcome) in enumerate(mutants, start=1):
        inner = f'<failure type="failure" message="{outcome}">diff</failure>' if outcome else ""
        cases.append(f'<testcase name="Mutant #{number}" file="{file}" line="{line}">{inner}</testcase>')
    return f'<?xml version="1.0" ?><testsuites><testsuite name="mutmut">{"".join(cases)}</testsuite></testsuites>'


@pytest.fixture
def mutmut(monkeypatch):
    """Stand in for the mutmut binary: ``report`` is what ``junitxml`` prints."""
    calls: list[list[str]] = []
    cwds: list[str] = []
    state = {"report": "", "cwds": cwds}
    real_run = subprocess.run

    def fake_run(args, **kwargs):
        if args[0] != "/bin/mutmut":
            return real_run(args, **kwargs)  # git, uname: not mutmut's business
        calls.append(list(args))
        cwds.append(kwargs["cwd"])
        stdout = state["report"] if args[1] == "junitxml" else ""
        if callable(stdout):
            stdout = stdout(kwargs["cwd"])
        return subprocess.CompletedProcess(args, 0, stdout=stdout, stderr="")

    monkeypatch.setattr(c20_mutation.shutil, "which", lambda name: "/bin/mutmut")
    monkeypatch.setattr(c20_mutation.subprocess, "run", fake_run)
    state["calls"] = calls
    return state


def test_only_surviving_mutants_are_read():
    report = _junit(("pkg/mod.py", 3, "bad_survived"), ("pkg/mod.py", 6, None), ("./pkg/mod.py", 6, "bad_survived"))
    assert surviving_mutants(report) == [("pkg/mod.py", 3), ("pkg/mod.py", 6)]


def test_output_that_is_not_a_report_is_an_error():
    # A run that could not be read must not pass for "no surviving mutant".
    with pytest.raises(ValueError):
        surviving_mutants("Traceback (most recent call last): ...")


def test_a_surviving_mutant_flags_the_statement_it_mutated(make_codebase, mutmut):
    codebase = make_codebase({"pkg/mod.py": SOURCE, "tests/test_mod.py": TEST})
    mutmut["report"] = _junit(("pkg/mod.py", 4, "bad_survived"), ("pkg/mod.py", 10, None))
    found = MutationKillRate().detect(codebase, RuleConfig())
    assert [(v.reason, v.file, v.line, v.end_line, v.symbol) for v in found] == [
        ("surviving_mutant", "pkg/mod.py", 2, 5, "total")
    ]
    assert [call[1] for call in mutmut["calls"]] == ["run", "junitxml"]


def test_every_mutant_killed_is_measured_and_clean(make_codebase, mutmut):
    codebase = make_codebase({"pkg/mod.py": SOURCE, "tests/test_mod.py": TEST})
    mutmut["report"] = _junit(("pkg/mod.py", 6, None))
    assert MutationKillRate().detect(codebase, RuleConfig()) == []


def test_no_mutant_at_all_is_not_measured(make_codebase, mutmut):
    codebase = make_codebase({"pkg/mod.py": SOURCE})
    mutmut["report"] = _junit()
    assert MutationKillRate().detect(codebase, RuleConfig()) is None


def test_without_mutmut_installed_nothing_is_measured(make_codebase, monkeypatch):
    monkeypatch.setattr(c20_mutation.shutil, "which", lambda name: None)
    assert MutationKillRate().detect(make_codebase({"pkg/mod.py": SOURCE}), RuleConfig()) is None


def test_a_mutmut_that_cannot_run_is_an_error(make_codebase, monkeypatch):
    def broken(args, **kwargs):
        raise subprocess.TimeoutExpired(args, 1800)

    monkeypatch.setattr(c20_mutation.shutil, "which", lambda name: "/bin/mutmut")
    monkeypatch.setattr(c20_mutation.subprocess, "run", broken)
    with pytest.raises(RuntimeError, match="mutmut"):
        MutationKillRate().detect(make_codebase({"pkg/mod.py": SOURCE}), RuleConfig())


def test_mutmut_runs_on_a_copy_never_in_the_users_tree(make_codebase, mutmut, tmp_path):
    # mutmut 2 mutates files in place: run in the user's root, a killed or
    # crashed run leaves their source mutated. It must only ever see a copy.
    codebase = make_codebase({"pkg/mod.py": SOURCE, "tests/test_mod.py": TEST})
    (tmp_path / "setup.cfg").write_text("[mutmut]\npaths_to_mutate=pkg/\n")
    seen = {}

    def report(cwd):
        copy = Path(cwd)
        seen["files"] = sorted(p.relative_to(copy).as_posix() for p in copy.rglob("*") if p.is_file())
        return _junit(("pkg/mod.py", 4, "bad_survived"))

    mutmut["report"] = report
    found = MutationKillRate().detect(codebase, RuleConfig())
    root = tmp_path.resolve()
    for cwd in mutmut["cwds"]:
        assert not Path(cwd).resolve().is_relative_to(root)
        assert not Path(cwd).exists()  # the copy is gone afterwards
    assert seen["files"] == ["pkg/mod.py", "setup.cfg", "tests/test_mod.py"]
    assert [(v.file, v.line) for v in found] == [("pkg/mod.py", 2)]


def test_a_path_mutmut_reports_inside_the_copy_maps_back_to_the_codebase(make_codebase, mutmut):
    codebase = make_codebase({"pkg/mod.py": SOURCE, "tests/test_mod.py": TEST})
    mutmut["report"] = lambda cwd: _junit((str(Path(cwd) / "pkg" / "mod.py"), 4, "bad_survived"))
    found = MutationKillRate().detect(codebase, RuleConfig())
    assert [(v.file, v.line) for v in found] == [("pkg/mod.py", 2)]


def test_a_timed_out_run_leaves_the_users_files_byte_identical(make_codebase, monkeypatch, tmp_path):
    # The timeout kill is exactly when mutmut 2 cannot restore what it
    # mutated; the user's tree must not be where that happens.
    codebase = make_codebase({"pkg/mod.py": SOURCE, "tests/test_mod.py": TEST})
    before = {p: p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()}

    def mutate_then_time_out(args, **kwargs):
        target = Path(kwargs["cwd"]) / "pkg" / "mod.py"
        target.write_text(target.read_text().replace("*", "/"))
        raise subprocess.TimeoutExpired(args, 1800)

    monkeypatch.setattr(c20_mutation.shutil, "which", lambda name: "/bin/mutmut")
    monkeypatch.setattr(c20_mutation.subprocess, "run", mutate_then_time_out)
    with pytest.raises(RuntimeError, match="mutmut"):
        MutationKillRate().detect(codebase, RuleConfig())
    assert {p: p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()} == before


def _write(root, files):
    for relpath, text in files.items():
        (root / relpath).parent.mkdir(parents=True, exist_ok=True)
        (root / relpath).write_text(text, encoding="utf-8")
    return root


def _tests_rows(verdict):
    (tablet,) = [t for t in verdict.tablets if t.name == "Tests"]
    return {row["number"]: row for row in tablet.commandments}


def test_mutation_runs_only_with_deep(tmp_path, mutmut):
    root = _write(tmp_path, {"pkg/mod.py": SOURCE, "tests/test_mod.py": TEST})
    mutmut["report"] = _junit(("pkg/mod.py", 6, "bad_survived"))
    assert 20 not in _tests_rows(run(root))
    assert mutmut["calls"] == []

    deep = run(root, Config(deep=True))
    assert _tests_rows(deep)[20]["status"] == "measured"
    assert _tests_rows(deep)[20]["violation_count"] == 1
    assert [(v.commandment, v.line) for v in deep.violations if v.reason == "surviving_mutant"] == [(20, 6)]
