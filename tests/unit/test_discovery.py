"""Discovery: which files a run judges. Inside git, what the repository
tracks or would track; outside, a walk. Migrations, vendored trees and
generated files are left out, and nothing is dropped without a word."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

from moses import loader
from moses.config import Config
from moses.engine import run
from moses.loader import load_codebase

CODE = "def f(x):\n    return x\n"


def _write(root: Path, files: dict[str, str]) -> Path:
    for relpath, text in files.items():
        (root / relpath).parent.mkdir(parents=True, exist_ok=True)
        (root / relpath).write_text(text, encoding="utf-8")
    return root


def _git(root: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
        cwd=root, check=True, capture_output=True,
    )


def _repository(root: Path, files: dict[str, str]) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    _git(root, "init", "-q")
    _write(root, files)
    return root


def _judged(codebase) -> list[str]:
    return [f.relpath for f in codebase.files]


# --- git or walk --------------------------------------------------------------


def test_inside_git_ignored_files_are_not_judged(tmp_path):
    # A generated client, a scratch script or a local virtualenv the
    # repository ignores is not the project's code, whatever a walk finds.
    root = _repository(tmp_path / "repo", {
        ".gitignore": "scratch/\nlocal_*.py\n",
        "pkg/a.py": CODE,
        "pkg/new.py": CODE,  # untracked, not ignored: about to be committed
        "scratch/try.py": CODE,
        "pkg/local_settings.py": CODE,
    })
    _git(root, "add", "pkg/a.py", ".gitignore")
    _git(root, "commit", "-q", "-m", "one")
    codebase = load_codebase(root)
    assert _judged(codebase) == ["pkg/a.py", "pkg/new.py"]
    assert codebase.discovery == {"method": "git"}


def test_a_sub_path_inside_git_is_listed_from_the_repository(tmp_path):
    root = _repository(tmp_path / "repo", {".gitignore": "*_local.py\n", "src/pkg/a.py": CODE,
                                           "src/pkg/b_local.py": CODE, "other/c.py": CODE})
    codebase = load_codebase(root / "src" / "pkg", Config(root=root))
    assert _judged(codebase) == ["src/pkg/a.py"]


def test_a_deleted_tracked_file_is_not_looked_for(tmp_path):
    root = _repository(tmp_path / "repo", {"a.py": CODE, "gone.py": CODE})
    _git(root, "add", ".")
    _git(root, "commit", "-q", "-m", "one")
    (root / "gone.py").unlink()
    assert _judged(load_codebase(root)) == ["a.py"]


def test_inside_git_a_package_named_like_a_build_directory_is_judged(tmp_path):
    # Git already says what the project's code is; a name-based ignore list
    # on top of it dropped packit-service's real `worker/helpers/build`
    # package, and would drop any service's `build` package without a word.
    root = _repository(tmp_path / "repo", {
        ".gitignore": "/build/\n",
        "pkg/build/core.py": CODE,
        "pkg/dist/__init__.py": CODE,
        "build/lib/pkg/core.py": CODE,  # setuptools' output: ignored by git
    })
    _git(root, "add", "pkg", ".gitignore")
    _git(root, "commit", "-q", "-m", "one")
    assert _judged(load_codebase(root)) == ["pkg/build/core.py", "pkg/dist/__init__.py"]


def test_inside_git_a_virtualenv_is_never_judged_even_when_committed(tmp_path):
    # A virtualenv (it holds `pyvenv.cfg`) is installed code whatever it is
    # called and whether or not git tracks it.
    root = _repository(tmp_path / "repo", {
        "pkg/a.py": CODE,
        "env/pyvenv.cfg": "home = /usr/bin\n",
        "env/lib/python3.12/site-packages/dep/x.py": CODE,
        "env/lib/python3.12/helper.py": CODE,
        "tools/.venv/pyvenv.cfg": "home = /usr/bin\n",  # untracked, not ignored
        "tools/.venv/bin/activate_this.py": CODE,
    })
    _git(root, "add", "pkg", "env")
    _git(root, "commit", "-q", "-m", "one")
    codebase = load_codebase(root)
    assert _judged(codebase) == ["pkg/a.py"]
    assert not any(relpath.startswith(("env/", "tools/")) for relpath in codebase.unjudged)


def test_outside_git_build_directories_are_still_skipped(tmp_path):
    # Without git nothing tells built output from source but the name.
    _write(tmp_path, {"pkg/a.py": CODE, "build/lib/pkg/a.py": CODE, "pkg/build/b.py": CODE})
    assert _judged(load_codebase(tmp_path)) == ["pkg/a.py"]


def test_outside_git_the_tree_is_walked(tmp_path):
    _write(tmp_path, {"pkg/a.py": CODE, ".venv/lib/b.py": CODE, "pkg/__pycache__/c.py": CODE})
    codebase = load_codebase(tmp_path)
    assert _judged(codebase) == ["pkg/a.py"]
    assert codebase.discovery == {"method": "walk"}


def test_when_git_is_missing_the_tree_is_walked_and_the_verdict_says_so(tmp_path, monkeypatch):
    root = _repository(tmp_path / "repo", {"a.py": CODE})
    monkeypatch.setenv("PATH", str(tmp_path / "no-git-here"))
    verdict = run(root)
    assert verdict.meta["discovery"] == {"method": "walk", "git_error": "git not found"}
    assert verdict.overview["file_count"] == 1


def test_when_git_fails_the_tree_is_walked_and_the_verdict_says_so(tmp_path, monkeypatch):
    root = _repository(tmp_path / "repo", {"a.py": CODE})
    failing = subprocess.CompletedProcess([], 129, b"", b"error: unknown option `exclude-standard'\n")
    monkeypatch.setattr(loader.subprocess, "run", lambda *_a, **_k: failing)
    verdict = run(root)
    assert verdict.meta["discovery"]["method"] == "walk"
    assert "unknown option" in verdict.meta["discovery"]["git_error"]
    assert verdict.overview["file_count"] == 1


def test_git_runs_no_fsmonitor_the_repository_configures(tmp_path):
    # core.fsmonitor names a program; a cloned repository's config must not
    # get to run one because Moses listed its files.
    marker = tmp_path / "fsmonitor-ran"
    hook = tmp_path / "fsmonitor.sh"
    hook.write_text(f"#!/bin/sh\ntouch {marker}\n", encoding="utf-8")
    hook.chmod(0o755)
    root = _repository(tmp_path / "repo", {"a.py": CODE})
    _git(root, "add", ".")
    _git(root, "commit", "-q", "-m", "one")
    _git(root, "config", "core.fsmonitor", str(hook))
    subprocess.run(["git", "status"], cwd=root, capture_output=True)  # the hook works when not disabled
    assert marker.exists()
    marker.unlink()

    assert _judged(load_codebase(root)) == ["a.py"]
    assert not marker.exists()


# --- default excludes ---------------------------------------------------------


def test_migrations_and_vendored_trees_are_excluded_and_counted(tmp_path):
    # Django migrations are written by a tool, vendored code by someone
    # else: neither is the project's to answer for. They are counted, so a
    # reader sees that something was left out.
    _write(tmp_path, {
        "app/models.py": CODE,
        "app/migrations/0001_initial.py": CODE,
        "app/migrations/__init__.py": "",
        "pkg/_vendor/six.py": CODE,
        "third_party/lib/x.py": CODE,
        "vendor/y.py": CODE,
        "scripts/legacy/old.py": CODE,
    })
    verdict = run(tmp_path, Config(excludes=["scripts/legacy/*"]))
    assert verdict.overview["file_count"] == 2  # app/models.py, and the empty migrations/__init__.py
    assert verdict.overview["excluded_file_count"] == 5
    assert verdict.skipped_files == []  # excluded by a glob: counted, not listed


def test_only_numbered_migration_modules_are_excluded(tmp_path):
    # A migration framework is hand-written code that happens to live in a
    # `migrations` package (django/db/migrations, tortoise-orm's, alembic's
    # env.py); only the numbered migrations a tool writes are left out.
    _write(tmp_path, {
        "app/migrations.py": CODE,
        "app/migrations/0001_initial.py": CODE,
        "orm/migrations/autodetector.py": CODE,
        "db/migrations/env.py": CODE,
    })
    assert _judged(load_codebase(tmp_path)) == [
        "app/migrations.py", "db/migrations/env.py", "orm/migrations/autodetector.py"
    ]


@pytest.mark.parametrize(
    ("relpath", "text"),
    [
        ("api/service_pb2.py", CODE),
        ("api/service_pb2_grpc.py", CODE),
        ("app/models.py", "# -*- coding: utf-8 -*-\n# Generated by Django 4.2 on 2024-01-01\n" + CODE),
        ("app/schema.py", '"""\nThis file is AUTO-GENERATED. Do not edit by hand.\n\nDO NOT EDIT\n"""\n' + CODE),
        ("app/parser.py", "# @generated by the grammar tool\n" + CODE),
    ],
)
def test_generated_files_are_skipped_and_listed(tmp_path, relpath, text):
    # A generated file's smells are its generator's; listing it says why the
    # file is missing from the Score.
    _write(tmp_path, {"app/real.py": CODE, relpath: text})
    verdict = run(tmp_path)
    assert {"file": relpath, "reason": "generated"} in verdict.skipped_files
    assert verdict.overview["file_count"] == 1


@pytest.mark.parametrize(
    "text",
    [
        "\n".join(f"x{i} = {i}" for i in range(5)) + "\n# Generated by make_tables.py. DO NOT EDIT\n",
        '"""Typification of the result items generated by the engines."""\n' + CODE,
        '"""Flows generated by old versions are upgraded here."""\n' + CODE,
    ],
)
def test_a_hand_written_file_that_mentions_generation_is_judged(tmp_path, text):
    # A marker below the fifth line, or "generated by" in a docstring's
    # prose (both seen in the Benchmark: searxng, mitmproxy), does not make
    # hand-written code generated.
    _write(tmp_path, {"a.py": text})
    verdict = run(tmp_path)
    assert verdict.skipped_files == [] and verdict.overview["file_count"] == 1


def test_files_that_cannot_be_decoded_or_parsed_are_listed_with_the_reason(tmp_path):
    _write(tmp_path, {"a.py": CODE, "broken.py": "def oops(:\n"})
    (tmp_path / "latin.py").write_bytes(b"NAME = '\xe9'\n")
    verdict = run(tmp_path)
    assert verdict.skipped_files == [
        {"file": "broken.py", "reason": "syntax_error"},
        {"file": "latin.py", "reason": "not UTF-8"},
    ]


def test_a_test_file_outside_the_judged_path_is_excluded_like_any_other(tmp_path):
    root = _write(tmp_path, {"src/pkg/a.py": CODE, "tests/test_a.py": CODE, "tests/vendor/test_v.py": CODE})
    codebase = load_codebase(root / "src", Config(root=root, tests=["tests"]))
    assert _judged(codebase) == ["src/pkg/a.py", "tests/test_a.py"]


def test_a_file_judged_by_name_is_judged_even_where_a_walk_would_skip_it(tmp_path):
    _write(tmp_path, {"build/tool.py": CODE})
    assert _judged(load_codebase(tmp_path / "build" / "tool.py")) == ["tool.py"]


def test_discovery_does_not_depend_on_the_working_directory(tmp_path, monkeypatch):
    root = _repository(tmp_path / "repo", {".gitignore": "b.py\n", "a.py": CODE, "b.py": CODE})
    monkeypatch.chdir(tmp_path)
    assert _judged(load_codebase(Path("repo"))) == ["a.py"]
    assert os.getcwd() == str(tmp_path)


def test_importing_a_module_left_out_does_not_import_its_package(tmp_path):
    # `from .version import V` reaches `pkg/version.py`, generated and left
    # out; it must not read as an import of `pkg` itself, which imports
    # `core` back and would close a cycle that does not exist (yt-dlp gained
    # 3409 such Violations when its generated version.py left).
    _write(tmp_path, {
        "pkg/__init__.py": "from .core import run\n",
        "pkg/core.py": "from .version import V\n\n\ndef run():\n    return V\n",
        "pkg/version.py": "# Autogenerated by release.py\nV = '1.0'\n",
        "pkg/_vendor/__init__.py": "",
        "pkg/_vendor/six.py": "X = 1\n",
        "pkg/compat.py": "from ._vendor.six import X\nfrom . import core\n",
    })
    verdict = run(tmp_path)
    assert {"file": "pkg/version.py", "reason": "generated"} in verdict.skipped_files
    assert [v for v in verdict.violations if v.commandment == 8 and v.reason == "cycle"] == []
