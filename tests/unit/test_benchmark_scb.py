"""scb-check's readings of the Benchmark are what the Convergent check holds
Moses against: a reading taken on the wrong commit, or a failure recorded as
a reading, would make agreement (or disagreement) meaningless."""

from __future__ import annotations

import fnmatch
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
    "files_scanned": 52,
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
        "files_scanned": 52,
        "judged_files": 0,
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


def _scb_check_excludes(path: Path, patterns: list[str]) -> bool:
    """scb-check 0.2.0's ``_is_user_excluded`` for a file outside its
    configuration's directory: the absolute path, segment by segment."""

    def segments(parts: tuple, pattern: tuple) -> bool:
        if not pattern:
            return not parts
        head, tail = pattern[0], pattern[1:]
        if head == "**":
            return any(segments(parts[index:], tail) for index in range(len(parts) + 1))
        return bool(parts) and fnmatch.fnmatch(parts[0], head) and segments(parts[1:], tail)

    parts = tuple(part for part in path.as_posix().split("/") if part)
    return any(segments(parts, tuple(part for part in p.split("/") if part)) for p in patterns)


PACKAGE = {
    "pkg/core.py": "def f(x):\n    return x\n",
    "pkg/tests/helpers.py": "X = 1\n",  # judged: the build declares only the root `tests` and test-named files
    "pkg/tests/test_core.py": "def test_f():\n    assert True\n",
    "pkg/core_test.py": "def test_g():\n    assert True\n",
    "pkg/migrations/0001_initial.py": "X = 1\n",
    "pkg/_vendor/six.py": "X = 1\n",
    "pkg/api_pb2.py": "X = 1\n",
    "pkg/[a].py": "def oops(:\n",  # does not parse; read as a glob, its name would match a.py
    "pkg/a.py": "A = 1\n",
    "pkg/legacy.pyw": "X = 1\n",
    "pkg/static/app.js": "var x = 1;\n",
    "pkg/ui/main.ts": "let x = 1;\n",
    "pkg/ui/view.py": "V = 1\n",
}


def test_scb_check_reads_exactly_the_files_moses_judges_as_source(tmp_path, monkeypatch):
    # Convergent compares two readings of the same code: scb-check must not
    # read tests, migrations, vendored, generated or unparsable files, nor
    # the JavaScript, TypeScript or .pyw files Moses never sees, and must
    # read every file Moses judges.
    cache = _checkout(tmp_path, monkeypatch)
    for relpath, text in PACKAGE.items():
        (cache / "demo" / relpath).parent.mkdir(parents=True, exist_ok=True)
        (cache / "demo" / relpath).write_text(text, encoding="utf-8")
    run, calls = _runner()
    reading, error = scb.read(REPO, cache, tmp_path / "empty", runner=run)
    assert error is None
    (command, _kwargs), = calls
    assert command[-2] == "--config"
    config = Path(command[-1])
    assert config.parent == tmp_path / "empty"  # ours, never one found in the checkout
    excluded = tomllib.loads(config.read_text(encoding="utf-8"))["exclude"]
    package = (cache / "demo" / "pkg").resolve()
    read = sorted(
        path.relative_to(package).as_posix()
        for path in package.rglob("*")
        if path.is_file() and not _scb_check_excludes(path, excluded)
    )
    assert read == ["a.py", "core.py", "tests/helpers.py", "ui/view.py"]
    assert reading["judged_files"] == 4  # beside scb-check's files_scanned, so a gap shows


def test_the_files_judged_are_found_as_the_build_finds_them(tmp_path, monkeypatch):
    # Inside git, git says what is source: a package named `build` is read.
    checkout = tmp_path / "demo"
    for relpath in ("pkg/core.py", "pkg/build/helper.py", "pkg/scratch.py"):
        (checkout / relpath).parent.mkdir(parents=True, exist_ok=True)
        (checkout / relpath).write_text("X = 1\n", encoding="utf-8")
    (checkout / ".gitignore").write_text("scratch.py\n", encoding="utf-8")
    subprocess.run(["git", "init", "-q"], cwd=checkout, check=True)
    judged = scb.judged_source(REPO, checkout)
    assert sorted(p.relative_to(checkout).as_posix() for p in judged) == ["pkg/build/helper.py", "pkg/core.py"]
