"""CLI integration: judge, compare, prompt, version, JSON/HTML output, exit codes.

The exit codes are what a CI gate reads: `judge` fails only a breached
`--fail-under`, `compare` only a change that made something worse, and both
exit 2 when they cannot answer (a usage or configuration error, nothing
measured, Verdicts that cannot be compared)."""

from __future__ import annotations

import json

import pytest
from click.testing import CliRunner

from moses import Verdict, engine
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
    assert result.exit_code == 0


def test_judge_writes_json_that_reads_back_as_a_verdict(tmp_path, fixtures_dir):
    out = tmp_path / "verdict.json"
    result = CliRunner().invoke(
        main,
        ["judge", str(fixtures_dir / "bad_example"), "--quiet", "--json", str(out)],
    )
    data = json.loads(out.read_text())
    # A poor Grade is a report, not a failure: only --fail-under fails a run.
    assert data["grade"] == "F" and result.exit_code == 0
    assert data["schema_version"] == 2
    assert 0 <= data["score"] <= 100
    assert len(data["tablets"]) == 7
    assert any(c["number"] == 3 for c in data["commandments"])
    assert data["violations"] and all(v["fingerprint"] for v in data["violations"])
    assert Verdict.from_dict(data).to_dict() == data  # what `moses compare` will read


def test_judge_of_nothing_measured_exits_2_with_a_null_score(tmp_path):
    # No Python file, no Score: a CI gate must not read "nothing judged" as a pass.
    (tmp_path / "empty").mkdir()
    out = tmp_path / "verdict.json"
    result = CliRunner().invoke(main, ["judge", str(tmp_path / "empty"), "--quiet", "--json", str(out)])
    assert result.exit_code == 2
    assert "nothing measured" in result.output
    data = json.loads(out.read_text())
    assert data["score"] is None and data["grade"] is None


@pytest.mark.parametrize("grade", ["A", "B", "C", "D", "E", "F"])
def test_judge_exits_zero_whatever_the_grade(monkeypatch, fixtures_dir, grade):
    # The Grade-based exit codes are gone: a team adopting Moses on a D
    # codebase must be able to run it in CI before choosing a threshold.
    monkeypatch.setattr(engine, "grade_for", lambda score: grade)
    result = CliRunner().invoke(main, ["judge", str(fixtures_dir / "good_example"), "--quiet"])
    assert result.exit_code == 0


# --- --fail-under and --strict ----------------------------------------------------

SUPPRESSED = """\
def load(path):
    try:
        return open(path).read()
    except Exception:  # moses: ignore[C18]
        pass
"""


def _project(root, source: str, toml: str | None = None):
    (root / "pkg").mkdir(parents=True, exist_ok=True)
    (root / "pkg" / "a.py").write_text(source, encoding="utf-8")
    if toml is not None:
        (root / "moses.toml").write_text(toml, encoding="utf-8")
    return root


def _judged(root, out, *options) -> tuple:
    result = CliRunner().invoke(main, ["judge", str(root), "--quiet", "--json", str(out), *options])
    return result, json.loads(out.read_text())


def test_fail_under_fails_only_a_score_below_it(tmp_path):
    root = _project(tmp_path / "p", SUPPRESSED)
    _, data = _judged(root, tmp_path / "v.json")
    score = data["score"]
    above = CliRunner().invoke(main, ["judge", str(root), "--quiet", "--fail-under", str(score + 0.01)])
    at =CliRunner().invoke(main, ["judge", str(root), "--quiet", "--fail-under", str(score)])
    assert above.exit_code == 1
    assert f"Score {score:.2f} is under --fail-under {score + 0.01:g}" in above.output
    assert at.exit_code == 0  # the threshold itself passes


def test_strict_makes_fail_under_count_suppressed_violations(tmp_path):
    # A suppression may lift the Score over a gate; --strict asks the gate to
    # count what was suppressed, so `# moses: ignore` cannot pass it.
    root = _project(tmp_path / "p", SUPPRESSED)
    _, data = _judged(root, tmp_path / "v.json")
    assert data["strict_score"] < data["score"]
    between = str((data["score"] + data["strict_score"]) / 2)
    plain = CliRunner().invoke(main, ["judge", str(root), "--quiet", "--fail-under", between])
    strict = CliRunner().invoke(main, ["judge", str(root), "--quiet", "--fail-under", between, "--strict"])
    assert plain.exit_code == 0
    assert strict.exit_code == 1
    assert f"strict Score {data['strict_score']:.2f} is under --fail-under" in strict.output


@pytest.mark.parametrize(
    "options",
    [["--strict"], ["--fail-under", "101"], ["--fail-under", "-1"], ["--fail-under", "high"]],
)
def test_a_meaningless_gate_is_a_usage_error(tmp_path, options):
    # --strict alone gates nothing, and no Score lies outside 0..100: either is
    # a mistake in the CI script, which must not pass silently.
    root = _project(tmp_path / "p", SUPPRESSED)
    result = CliRunner().invoke(main, ["judge", str(root), "--quiet", *options])
    assert result.exit_code == 2


def test_a_configuration_error_names_the_key_and_the_file_and_exits_2(tmp_path):
    root = _project(tmp_path / "p", SUPPRESSED, toml="[rules.C16]\nmin_clone_size = 3\n")
    result = CliRunner().invoke(main, ["judge", str(root), "--quiet"])
    assert result.exit_code == 2
    assert "min_clone_size" in result.output
    assert str((root / "moses.toml").resolve()) in result.output
    assert "Traceback" not in result.output


def test_help_says_what_the_exit_codes_mean():
    judge_help = CliRunner().invoke(main, ["judge", "--help"]).output
    compare_help = CliRunner().invoke(main, ["compare", "--help"]).output
    for help_text in (judge_help, compare_help):
        assert "Exit codes" in help_text
    assert "--fail-under" in judge_help and "--strict" in judge_help
    assert "--force" in compare_help


# --- compare ------------------------------------------------------------------

# One function before and after a change to its handler: only the handler
# differs, so a Delta between them is exactly what the change did.
HANDLED = """\
from pathlib import Path


def load(path: str) -> str | None:
    try:
        return Path(path).read_text()
    except OSError:
        return None
"""

SWALLOWED = HANDLED.replace("except OSError:\n        return None", "except Exception:\n        pass")


def _two_verdicts(tmp_path, before_source: str, after_source: str, toml: str | None = None):
    root = _project(tmp_path / "p", before_source, toml)
    before, after = tmp_path / "before.json", tmp_path / "after.json"
    _judged(root, before)
    _project(root, after_source)
    _judged(root, after)
    return before, after


def _compare(*args):
    return CliRunner().invoke(main, ["compare", *map(str, args)])


def test_compare_of_a_change_that_adds_a_violation_exits_1_and_names_it(tmp_path):
    before, after = _two_verdicts(tmp_path, HANDLED, SWALLOWED)
    result = _compare(before, after)
    assert result.exit_code == 1
    assert "New: " in result.output and "#18 empty_handler pkg/a.py" in result.output
    assert "ErrorHandling" in result.output


def test_compare_of_a_fix_exits_0(tmp_path):
    before, after = _two_verdicts(tmp_path, SWALLOWED, HANDLED)
    result = _compare(before, after)
    assert result.exit_code == 0
    assert "Fixed: 1" in result.output


def test_compare_writes_the_delta_as_json(tmp_path):
    before, after = _two_verdicts(tmp_path, HANDLED, SWALLOWED)
    out = tmp_path / "delta.json"
    _compare(before, after, "--json", out)
    delta = json.loads(out.read_text())
    assert delta["comparable"] is True
    assert [(v["commandment"], v["reason"]) for v in delta["new"]] == [(18, "empty_handler")]
    assert {t["name"] for t in delta["tablets"]} >= {"ErrorHandling", "Tests"}


# One function's two empty handlers become one, in a helper it calls twice.
STOP_TWICE = """\
import os
import signal


def loop_stop(pid: int) -> None:
    try:
        os.killpg(pid, signal.SIGTERM)
    except OSError:
        pass
    try:
        os.killpg(pid, signal.SIGKILL)
    except OSError:
        pass
"""

STOP_THROUGH_A_HELPER = """\
import os
import signal


def _signal_group(pid: int, sig: int) -> None:
    try:
        os.killpg(pid, sig)
    except OSError:
        pass


def loop_stop(pid: int) -> None:
    _signal_group(pid, signal.SIGTERM)
    _signal_group(pid, signal.SIGKILL)
"""


def test_compare_of_a_refactor_that_moves_a_violation_exits_0(tmp_path):
    # The handler that moved into the helper is not new: a gate that failed
    # this would fail the refactor that removed the other one.
    before, after = _two_verdicts(tmp_path, STOP_TWICE, STOP_THROUGH_A_HELPER)
    result = _compare(before, after)
    assert result.exit_code == 0, result.output
    assert "New: 0" in result.output and "Fixed: 1" in result.output
    assert "Moved: 1" in result.output
    assert "(loop_stop) -> pkg/a.py:" in result.output and "(_signal_group)" in result.output


def _tablet_score(path, name: str, change: float, flagged: float):
    """The saved Verdict at ``path`` with the Tablet ``name``'s score moved by
    ``change`` and its flagged amount by ``flagged``."""
    data = json.loads(path.read_text())
    tablet = next(t for t in data["tablets"] if t["name"] == name)
    tablet["score"] += change
    tablet["population"]["flagged"] += flagged
    path.write_text(json.dumps(data))


def test_compare_fails_a_worse_tablet_even_without_a_new_violation(tmp_path):
    # A flagged statement that grows can raise what a Tablet flags with no
    # new Violation: the Tablet is worse all the same.
    before, after = _two_verdicts(tmp_path, SWALLOWED, SWALLOWED)
    _tablet_score(after, "Clarity", -0.01, flagged=+1)
    assert _compare(before, after).exit_code == 1


def test_compare_reads_tablet_scores_at_two_decimals(tmp_path):
    # The same code judged twice must pass however the float arithmetic falls.
    before, after = _two_verdicts(tmp_path, SWALLOWED, SWALLOWED)
    _tablet_score(after, "Clarity", -0.004, flagged=+1)
    assert _compare(before, after).exit_code == 0


def test_compare_refuses_verdicts_judged_differently_unless_forced(tmp_path):
    before, after = _two_verdicts(tmp_path, HANDLED, SWALLOWED)
    (tmp_path / "p" / "moses.toml").write_text("disable = [25]\n")
    _judged(tmp_path / "p", after)
    refused = _compare(before, after)
    assert refused.exit_code == 2
    assert "not comparable" in refused.output
    assert "configuration (sha256 of [tool.moses]) differs" in refused.output
    assert "-#25" in refused.output
    forced = _compare(before, after, "--force")
    assert forced.exit_code == 1  # compared after all: the new #18 fails it
    assert "NOT COMPARABLE" in forced.output and "#18 empty_handler" in forced.output


def test_compare_of_files_that_are_not_verdicts_exits_2(tmp_path):
    before, _ = _two_verdicts(tmp_path, HANDLED, HANDLED)
    garbage = tmp_path / "garbage.json"
    garbage.write_text("{not json")
    old_schema = tmp_path / "old.json"
    old_schema.write_text(json.dumps({"schema_version": 1, "score": 50.0}))
    malformed = tmp_path / "malformed.json"
    malformed.write_text(json.dumps({"schema_version": 2, "tablets": [{"score": 50.0}]}))
    for other in (garbage, old_schema, malformed, tmp_path / "missing.json"):
        result = _compare(before, other)
        assert result.exit_code == 2, other
        assert "Traceback" not in result.output
    assert "not a saved Verdict" in _compare(before, garbage).output
    assert "schema_version 1" in _compare(before, old_schema).output


# A dead public wrapper that only forwards to the private method doing the
# work, and the one test that called it. `app` serves through `run`.
POLL_RUNNER = '''\
"""Polls each source once."""


class PollRunner:
    """One poll over the sources it was given."""

    def __init__(self, sources: list[str]) -> None:
        self._sources = sources

    def run(self) -> list[str]:
        """The distinct sources one poll saw, sorted."""
        return sorted(self._poll_all_inner())

    def poll_all_inner(self) -> list[str]:
        return self._poll_all_inner()

    def _poll_all_inner(self) -> list[str]:
        return list(dict.fromkeys(source.strip() for source in self._sources))
'''

POLL_SERVICE = {
    "pkg/__init__.py": "",
    "pkg/poll_runner.py": POLL_RUNNER,
    "pkg/app.py": (
        "from pkg.poll_runner import PollRunner\n\n\n"
        "def serve(sources: list[str]) -> int:\n"
        '    """How many distinct sources one poll saw."""\n'
        "    return len(PollRunner(sources).run())\n"
    ),
    "tests/test_app.py": (
        "from pkg.app import serve\n\n\n"
        "def test_serve_counts_distinct_sources():\n"
        '    assert serve(["a", "a ", "b"]) == 2\n'
    ),
    "tests/test_wrapper.py": (
        "from pkg.poll_runner import PollRunner\n\n\n"
        "def test_poll_all_inner_dedupes():\n"
        '    assert PollRunner(["a", "a"]).poll_all_inner() == ["a"]\n'
    ),
}


def test_compare_of_deleting_a_dead_wrapper_and_its_test_exits_0(tmp_path):
    # Deleting dead code makes nothing worse: the gate a campaign ran under
    # must let it through. The deleted test was the only one importing the
    # module, but the module's sole importer, `app`, is tested, so the module
    # stays tested; the wrapper's pass-through is fixed.
    root = tmp_path / "p"
    for name, source in POLL_SERVICE.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(source, encoding="utf-8")
    before, after = tmp_path / "before.json", tmp_path / "after.json"
    _judged(root, before)
    (root / "tests" / "test_wrapper.py").unlink()
    wrapper = "    def poll_all_inner(self) -> list[str]:\n        return self._poll_all_inner()\n\n"
    (root / "pkg" / "poll_runner.py").write_text(POLL_RUNNER.replace(wrapper, ""), encoding="utf-8")
    _judged(root, after)
    result = _compare(before, after)
    assert result.exit_code == 0, result.output
    assert "New: 0" in result.output
    assert "#3 pass_through pkg/poll_runner.py" in result.output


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


# --- headroom ---------------------------------------------------------------

# Surface 5, 14 statements: depth 2.8, on #1's Budget. `app` imports three
# modules, one over the fan-out Budget the project sets.
ON_THE_EDGE = {
    "pkg/__init__.py": "",
    "pkg/settlement.py": "".join(f"X{n} = {n}\n" for n in range(4))
    + "".join(f"\n\ndef {name}():\n    return 0\n" for name in "abcde"),
    "pkg/app.py": "from pkg import settlement\nfrom pkg import b\nfrom pkg import c\n",
    "pkg/b.py": "X = 1\n",
    "pkg/c.py": "X = 1\n",
}


def _edge_lines(output: str) -> list[str]:
    return [line for line in output.splitlines() if line.lstrip().startswith("#")]


def test_headroom_lists_the_nearest_budget_cliffs_first(tmp_path):
    # A change that crosses a cliff flips many Violations at once: the
    # command names the units nearest one before the change is made.
    root = tmp_path / "p"
    for relpath, text in ON_THE_EDGE.items():
        (root / relpath).parent.mkdir(parents=True, exist_ok=True)
        (root / relpath).write_text(text, encoding="utf-8")
    (root / "moses.toml").write_text("[rules.C8]\nfanout_budget = 2\n", encoding="utf-8")
    result = CliRunner().invoke(main, ["headroom", str(root)])
    assert result.exit_code == 0
    assert result.output.startswith("Nearest Budget cliffs (#1, #2, #8)")
    lines = _edge_lines(result.output)
    assert lines[0].strip() == "#1 shallow_module  pkg/settlement.py  depth 2.80, Budget 2.8  1 statement fewer flags 5"
    assert "#8 fan_out  pkg/app.py  fan-out 3, Budget 2  1 module fewer clear 3" in [line.strip() for line in lines]
    top = CliRunner().invoke(main, ["headroom", str(root), "--top", "1"])
    assert top.exit_code == 0
    assert [line.strip() for line in _edge_lines(top.output)] == [lines[0].strip()]


def test_headroom_of_a_tree_with_no_cliff_says_so(tmp_path):
    (tmp_path / "p").mkdir()
    (tmp_path / "p" / "a.py").write_text("X = 1\n", encoding="utf-8")
    result = CliRunner().invoke(main, ["headroom", str(tmp_path / "p")])
    assert result.exit_code == 0
    assert "No unit is judged against a cliff Budget" in result.output


def test_headroom_with_a_broken_configuration_exits_2(tmp_path):
    root = _project(tmp_path / "p", SUPPRESSED, toml="[rules.C8]\nfanout_limit = 3\n")
    result = CliRunner().invoke(main, ["headroom", str(root)])
    assert result.exit_code == 2
    assert "fanout_limit" in result.output and "Traceback" not in result.output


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
