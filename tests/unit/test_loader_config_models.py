"""Loader, Config, and model behaviour."""

from __future__ import annotations

from pathlib import Path

import pytest

from moses.commandments import ALL_COMMANDMENTS
from moses.config import Config
from moses.loader import load_codebase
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
    cb = load_codebase(tmp_path, excludes=["*_generated.py"])
    rels = {f.relpath for f in cb.files}
    assert "a.py" in rels
    assert "b_generated.py" not in rels


def _repository(tmp_path: Path) -> Path:
    for relpath in ("src/pkg/__init__.py", "src/pkg/core.py", "tests/test_core.py",
                    "docs/conf.py", "setup.py", "src/pkg/.venv/junk.py"):
        (tmp_path / relpath).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / relpath).write_text("x = 1\n")
    return tmp_path


def test_include_loads_the_source_and_its_tests_and_nothing_beside_them(tmp_path: Path):
    # The Benchmark judges a repository's package together with its tests,
    # from the repository root, so that a test's `import pkg` reaches the
    # package: docs, build scripts and ignored directories stay out.
    cb = load_codebase(_repository(tmp_path), include=["src/pkg", "tests"])
    assert [f.relpath for f in cb.files] == ["src/pkg/__init__.py", "src/pkg/core.py", "tests/test_core.py"]
    assert cb.root == tmp_path.resolve()


def test_without_include_the_whole_tree_is_loaded(tmp_path: Path):
    cb = load_codebase(_repository(tmp_path))
    assert {f.relpath for f in cb.files} == {
        "src/pkg/__init__.py", "src/pkg/core.py", "tests/test_core.py", "docs/conf.py", "setup.py"
    }
    assert [f.relpath for f in load_codebase(tmp_path, include=["."]).files] == [
        f.relpath for f in cb.files
    ]


def test_include_and_excludes_combine(tmp_path: Path):
    cb = load_codebase(_repository(tmp_path), excludes=["core.py"], include=["src/pkg", "tests"])
    assert [f.relpath for f in cb.files] == ["src/pkg/__init__.py", "tests/test_core.py"]


def test_a_directory_named_twice_is_loaded_once(tmp_path: Path):
    cb = load_codebase(_repository(tmp_path), include=["src", "src/pkg"])
    assert [f.relpath for f in cb.files] == ["src/pkg/__init__.py", "src/pkg/core.py"]


@pytest.mark.parametrize("entry", ["/etc", "../outside", "src/../../outside", ""])
def test_an_include_outside_the_root_is_refused(tmp_path: Path, entry: str):
    with pytest.raises(ValueError):
        load_codebase(_repository(tmp_path), include=[entry])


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


def test_config_from_file(tmp_path: Path):
    cfg_file = tmp_path / "moses.yaml"
    cfg_file.write_text("disabled: [11, 13]\nexcludes: ['*.gen.py']\ndeep: true\n")
    cfg = Config.from_file(cfg_file)
    assert not cfg.is_enabled(11)
    assert "*.gen.py" in cfg.excludes
    assert cfg.deep
    assert len(cfg.commandments.configs) == len(ALL_COMMANDMENTS)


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


def test_config_from_file_enabled_list_is_the_whole_list(tmp_path: Path):
    cfg_file = tmp_path / "moses.yaml"
    cfg_file.write_text("enabled: [11, 13]\n")
    cfg = Config.from_file(cfg_file)
    assert [c.number for c in ALL_COMMANDMENTS if cfg.is_enabled(c.number)] == [11, 13]


def test_enable_re_enables_a_rule_the_config_file_disabled(tmp_path: Path):
    cfg_file = tmp_path / "moses.yaml"
    cfg_file.write_text("disabled: [11, 13]\n")
    cfg = Config.from_file(cfg_file).with_overrides(enable=[13], disable=[25])
    assert (cfg.is_enabled(11), cfg.is_enabled(13), cfg.is_enabled(25)) == (False, True, False)


def test_a_tool_path_in_the_config_file_is_ignored_like_any_unknown_key(tmp_path: Path):
    # `jscpd_path` and `mutmut_path` were accepted and read by nothing: a
    # setting that changes nothing must not look like one. Like any key Moses
    # does not know, they are ignored, and Config does not carry them.
    cfg_file = tmp_path / "moses.yaml"
    cfg_file.write_text("disabled: [11]\njscpd_path: /opt/jscpd\nmutmut_path: /opt/mutmut\n")
    cfg = Config.from_file(cfg_file)
    assert not cfg.is_enabled(11)
    assert not hasattr(cfg, "jscpd_path") and not hasattr(cfg, "mutmut_path")
