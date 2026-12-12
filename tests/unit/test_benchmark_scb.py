"""scb-check's readings of the Benchmark are what the Convergent check holds
Moses against: a reading taken on the wrong commit, or a failure recorded as
a reading, would make agreement (or disagreement) meaningless."""

from __future__ import annotations

import json
import subprocess
import tomllib
from pathlib import Path

from evals.benchmark import scb
from evals.benchmark.build import Repo

REPO = Repo("demo", "https://example.invalid/demo.git", "a" * 40, "library", "pkg", ("tests",), "<1k")
OUTPUT = {
    "verbosity": 0.05,
    "erosion": 0.4349316585,
    "cog_erosion": 0.723,
    "total_loc": 3588,
    "clone_loc": 136,
    "total_functions": 241,
}


def _checkout(tmp_path, monkeypatch, head="a" * 40):
    (tmp_path / "cache" / "demo" / "pkg").mkdir(parents=True)
    (tmp_path / "empty").mkdir()
    monkeypatch.setattr(scb, "_head", lambda _checkout: head)
    return tmp_path / "cache"


def _runner(returncode=1, stdout=json.dumps(OUTPUT), stderr="warning: a .js file did not parse\n"):
    calls = []

    def run(command, **kwargs):
        calls.append((command, kwargs))
        return subprocess.CompletedProcess(command, returncode, stdout, stderr)

    return run, calls


def test_a_reading_keeps_the_fields_compared_and_the_commit_they_were_read_on(tmp_path, monkeypatch):
    cache = _checkout(tmp_path, monkeypatch)
    run, calls = _runner()  # exit 1: scb-check found something, which is not a failure
    reading, error = scb.read(REPO, cache, tmp_path / "empty", runner=run)
    assert error is None
    assert reading == {
        "sha": "a" * 40,
        "path": "pkg",
        "erosion": 0.434932,
        "cog_erosion": 0.723,
        "clone_loc": 136,
        "total_loc": 3588,
    }
    (command, kwargs), = calls
    assert command[-6:-2] == ["check", str(cache / "demo" / "pkg"), "--output-format", "json"]
    assert scb.TOOL in command  # the version is pinned: another may measure otherwise
    assert kwargs["cwd"] == tmp_path / "empty"  # never inside the checkout


def test_what_scb_check_says_on_stderr_is_kept_per_repository(tmp_path, monkeypatch):
    cache = _checkout(tmp_path, monkeypatch)
    run, _ = _runner()
    scb.read(REPO, cache, tmp_path, runner=run)
    assert "did not parse" in (cache / "scb" / "demo.err").read_text(encoding="utf-8")


def test_a_crash_or_an_unreadable_output_is_a_failure_not_a_reading(tmp_path, monkeypatch):
    cache = _checkout(tmp_path, monkeypatch)
    crashed, _ = _runner(returncode=2, stdout="", stderr="Traceback ...\nValueError: boom\n")
    assert scb.read(REPO, cache, tmp_path, runner=crashed) == (None, "exit 2: ValueError: boom")
    garbled, _ = _runner(stdout="not json")
    reading, error = scb.read(REPO, cache, tmp_path, runner=garbled)
    assert reading is None and error.startswith("unreadable output")
    partial, _ = _runner(stdout=json.dumps({"erosion": 0.1, "cog_erosion": 0.2}))
    reading, error = scb.read(REPO, cache, tmp_path, runner=partial)
    assert reading is None and "clone_loc" in error


def test_a_checkout_not_at_the_pinned_commit_is_not_read(tmp_path, monkeypatch):
    cache = _checkout(tmp_path, monkeypatch, head="b" * 40)
    run, calls = _runner()
    reading, error = scb.read(REPO, cache, tmp_path, runner=run)
    assert reading is None and "pinned commit" in error and not calls


def test_every_repository_is_either_read_or_listed_as_a_failure(tmp_path, monkeypatch):
    cache = _checkout(tmp_path, monkeypatch)
    missing = Repo("gone", REPO.url, "c" * 40, "library", "pkg", (), "<1k")
    run, _ = _runner()
    table = scb.read_all([REPO, missing], cache, jobs=2, runner=run)
    assert list(table["repositories"]) == ["demo"]
    assert table["failures"] == {"gone": "no checkout of gone/pkg: run evals.benchmark.build first"}
    assert table["tool"] == scb.TOOL


def test_scb_check_reads_only_the_python_files_moses_judges(tmp_path, monkeypatch):
    # scb-check also parses JavaScript, TypeScript, C++, Rust...: a package
    # shipping a bundled frontend would be measured on code Moses never sees.
    cache = _checkout(tmp_path, monkeypatch)
    run, calls = _runner()
    scb.read(REPO, cache, tmp_path / "empty", runner=run)
    (command, _kwargs), = calls
    assert command[-2] == "--config"
    config = Path(command[-1])
    assert config.parent == tmp_path / "empty"  # ours, never one found in the checkout
    excluded = tomllib.loads(config.read_text(encoding="utf-8"))["exclude"]
    assert {"**/*.js", "**/*.ts", "**/*.rs", "**/*.cpp"} <= set(excluded)
    assert not any(pattern.endswith(("/*.py", "/*.pyw")) for pattern in excluded)


def test_scb_check_reads_no_test_file_the_source_tablets_leave_out(tmp_path, monkeypatch):
    # 39 Benchmark packages hold their tests inside the package (saleor 1754
    # of 4385 files); Moses judges the source without them, so scb-check must.
    cache = _checkout(tmp_path, monkeypatch)
    run, calls = _runner()
    scb.read(REPO, cache, tmp_path / "empty", runner=run)
    (command, _kwargs), = calls
    excluded = tomllib.loads(Path(command[-1]).read_text(encoding="utf-8"))["exclude"]
    assert {"**/tests/**", "**/test/**", "**/test_*.py", "**/*_test.py", "**/conftest.py"} <= set(excluded)
