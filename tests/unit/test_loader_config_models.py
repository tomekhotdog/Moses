"""Loader, Config, and model behaviour."""

from __future__ import annotations

from pathlib import Path

import pytest

from moses.commandments import ALL_COMMANDMENTS
from moses.config import Config
from moses.loader import load_codebase, matches
from moses.models import SourceFile


def test_loader_ignores_venv_and_git(tmp_path: Path):
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "mod.py").write_text("x = 1\n")
    (tmp_path / ".venv").mkdir()
    (tmp_path / ".venv" / "junk.py").write_text("y = 2\n")
    (tmp_path / "__pycache__").mkdir()
    (tmp_path / "__pycache__" / "c.py").write_text("z = 3\n")
    cb = load_codebase(tmp_path)
    rels = {f.relpath for f in cb.files}
    assert "pkg/mod.py" in rels
    assert not any(".venv" in r for r in rels)
    assert not any("__pycache__" in r for r in rels)


def test_loader_excludes_glob(tmp_path: Path):
    (tmp_path / "a.py").write_text("a = 1\n")
    (tmp_path / "b_generated.py").write_text("b = 2\n")
    cb = load_codebase(tmp_path, Config(excludes=["*_generated.py"]))
    rels = {f.relpath for f in cb.files}
    assert "a.py" in rels
    assert "b_generated.py" not in rels


def _repository(tmp_path: Path) -> Path:
    for relpath in ("src/pkg/__init__.py", "src/pkg/core.py", "tests/test_core.py",
                    "tests/helpers.py", "docs/conf.py", "setup.py", "src/pkg/.venv/junk.py"):
        (tmp_path / relpath).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / relpath).write_text("x = 1\n")
    return tmp_path


def test_a_sub_path_is_judged_with_the_declared_tests_and_nothing_beside_them(tmp_path: Path):
    # `moses judge src/pkg` in a project that declares its tests: the tests
    # under `tests/` join the package, paths stay relative to the project
    # root so that a test's `import pkg` reaches the package; docs, build
    # scripts and ignored directories stay out.
    root = _repository(tmp_path)
    cb = load_codebase(root / "src" / "pkg", Config(root=root, tests=["tests"]))
    assert [(f.relpath, f.is_test) for f in cb.files] == [
        ("src/pkg/__init__.py", False), ("src/pkg/core.py", False),
        ("tests/helpers.py", True), ("tests/test_core.py", True),
    ]
    assert cb.root == tmp_path.resolve()


def test_without_declared_tests_only_the_judged_path_is_loaded(tmp_path: Path):
    root = _repository(tmp_path)
    cb = load_codebase(root / "src" / "pkg", Config(root=root))
    assert [f.relpath for f in cb.files] == ["src/pkg/__init__.py", "src/pkg/core.py"]
    assert {f.relpath for f in load_codebase(root).files} == {
        "src/pkg/__init__.py", "src/pkg/core.py", "tests/test_core.py", "tests/helpers.py",
        "docs/conf.py", "setup.py",
    }


def test_declared_source_leaves_out_what_it_does_not_name_but_not_the_tests(tmp_path: Path):
    root = _repository(tmp_path)
    cb = load_codebase(root, Config(root=root, source=["src"], tests=["tests"]))
    assert [f.relpath for f in cb.files] == [
        "src/pkg/__init__.py", "src/pkg/core.py", "tests/helpers.py", "tests/test_core.py"
    ]


def test_declared_tests_and_excludes_combine(tmp_path: Path):
    root = _repository(tmp_path)
    cb = load_codebase(root / "src", Config(root=root, tests=["tests"], excludes=["core.py", "helpers.py"]))
    assert [f.relpath for f in cb.files] == ["src/pkg/__init__.py", "tests/test_core.py"]


def test_a_judged_path_outside_the_project_root_is_refused(tmp_path: Path):
    root = _repository(tmp_path / "project")
    (tmp_path / "elsewhere").mkdir()
    with pytest.raises(ValueError, match="outside the project root"):
        load_codebase(tmp_path / "elsewhere", Config(root=root))


@pytest.mark.parametrize(
    ("glob", "relpath", "matched"),
    [
        ("tests", "tests/unit/test_a.py", True),  # a directory matches what is below it
        ("tests", "src/pkg/tests/test_a.py", True),  # no slash: a name at any depth
        ("tests", "src/pkg/contests.py", False),
        ("tests/*.py", "tests/unit/test_a.py", False),  # `*` stays in its segment
        ("tests/**/*.py", "tests/test_a.py", True),  # `**` spans none or more
        ("tests/**/*.py", "tests/unit/deep/test_a.py", True),
        ("tests/**/*.py", "src/tests/test_a.py", False),  # with a slash: from the root
        ("**/migrations/*.py", "app/migrations/0001_initial.py", True),
        ("**/migrations/*.py", "migrations/0001_initial.py", True),
        ("*_pb2.py", "api/v1/service_pb2.py", True),
        ("scripts/legacy/*", "scripts/legacy/old/run.py", True),
        ("test_?.py", "test_a.py", True),
        ("[!x]*.py", "x.py", False),
        ("./src", "src/a.py", True),
    ],
)
def test_globs_match_as_in_gitignore(glob, relpath, matched):
    assert matches(relpath, [glob]) is matched


def test_source_file_is_test_detection(tmp_path: Path):
    f1 = SourceFile(path=tmp_path / "test_foo.py", relpath="test_foo.py", text="")
    f2 = SourceFile(path=tmp_path / "foo.py", relpath="tests/foo.py", text="")
    f3 = SourceFile(path=tmp_path / "bar.py", relpath="src/bar.py", text="")
    assert f1.is_test
    assert f2.is_test
    assert not f3.is_test


def test_a_conftest_is_a_test_file_wherever_it_lives(tmp_path: Path):
    # pytest loads conftest.py as part of the tests, even beside the source
    # (`src/pkg/conftest.py`): judged as source, its fixtures read as an
    # untested module and its helpers as public surface.
    conftest = SourceFile(path=tmp_path / "pkg" / "conftest.py", relpath="pkg/conftest.py", text="")
    config = SourceFile(path=tmp_path / "pkg" / "config.py", relpath="pkg/config.py", text="")  # guard
    assert conftest.is_test
    assert not config.is_test


def test_rule_tables_are_consistent():
    # Every Commandment is described, belongs to one Tablet and is listed once.
    from moses.commandments.descriptions import DESCRIPTIONS
    from moses.tablets import TABLETS, tablet_of

    numbers = [c.number for c in ALL_COMMANDMENTS]
    assert numbers == sorted(set(numbers))
    assert set(DESCRIPTIONS) == set(range(1, 35))
    assert set(numbers) == set(DESCRIPTIONS) - {19}  # #19 (test isolation) is planned
    assert sorted(n for t in TABLETS for n in t.commandments) == sorted(DESCRIPTIONS)
    assert all(tablet_of(n) for n in numbers)
