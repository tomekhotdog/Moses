"""`[tool.moses]`: where the configuration is found, what it may say, and how
a mistake in it is reported."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest
from click.testing import CliRunner

from moses.cli import main
from moses.config import Config, ConfigError
from moses.engine import run

REPOSITORY = Path(__file__).resolve().parents[2]


def _write(root: Path, files: dict[str, str]) -> Path:
    for relpath, text in files.items():
        (root / relpath).parent.mkdir(parents=True, exist_ok=True)
        (root / relpath).write_text(text, encoding="utf-8")
    return root


def _git_init(root: Path) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    return root


# --- discovery ----------------------------------------------------------------


def test_the_configuration_is_found_upward_from_the_judged_path(tmp_path):
    # `moses judge src/pkg` must read the project's configuration, not judge
    # the package as if it had none.
    _write(tmp_path, {"pyproject.toml": "[tool.moses]\ndisable = [25]\n", "src/pkg/a.py": "x = 1\n"})
    config = Config.discover(tmp_path / "src" / "pkg")
    assert config.root == tmp_path.resolve()
    assert config.file == (tmp_path / "pyproject.toml").resolve()
    assert not config.is_enabled(25)


def test_a_pyproject_without_a_moses_table_is_passed_over(tmp_path):
    # A package's own pyproject.toml (a monorepo member) says nothing about
    # Moses: the search goes on up to the one that does.
    _write(tmp_path, {
        "moses.toml": "disable = [13]\n",
        "packages/one/pyproject.toml": "[project]\nname = 'one'\n",
        "packages/one/one.py": "x = 1\n",
    })
    config = Config.discover(tmp_path / "packages" / "one")
    assert config.file == (tmp_path / "moses.toml").resolve()
    assert config.root == tmp_path.resolve()
    assert not config.is_enabled(13)


def test_the_search_stops_at_the_git_root(tmp_path):
    # A configuration above the repository belongs to some other project.
    _write(tmp_path, {"pyproject.toml": "[tool.moses]\ndisable = [25]\n"})
    repository = _git_init(tmp_path / "repo")
    _write(repository, {"pkg/a.py": "x = 1\n"})
    config = Config.discover(repository / "pkg")
    assert config.file is None
    assert config.is_enabled(25)
    assert config.root == repository.resolve()  # the git root is the project root


def test_without_configuration_or_git_the_judged_path_is_the_project_root(tmp_path):
    _write(tmp_path, {"pkg/a.py": "x = 1\n"})
    config = Config.discover(tmp_path / "pkg")
    assert config.root == (tmp_path / "pkg").resolve()
    assert config.describe() == {"file": None, "sha256": None}


def test_a_configuration_file_given_overrides_discovery(tmp_path):
    _write(tmp_path, {
        "pyproject.toml": "[tool.moses]\ndisable = [25]\n",
        "ci/strict.toml": "disable = [13]\n",
        "ci/pkg/a.py": "x = 1\n",
    })
    config = Config.discover(tmp_path / "ci" / "pkg", tmp_path / "ci" / "strict.toml")
    assert (config.is_enabled(25), config.is_enabled(13)) == (True, False)
    assert config.root == (tmp_path / "ci").resolve()


def test_a_judged_path_outside_the_given_configuration_s_project_is_refused(tmp_path):
    # Globs are relative to the project root; a tree outside it has no
    # relative path to match them against.
    _write(tmp_path, {"ci/moses.toml": "", "elsewhere/a.py": "x = 1\n"})
    with pytest.raises(ConfigError, match="outside the project root"):
        Config.discover(tmp_path / "elsewhere", tmp_path / "ci" / "moses.toml")


def test_two_configurations_in_one_directory_are_refused(tmp_path):
    # Which of the two applies would be a guess.
    _write(tmp_path, {"pyproject.toml": "[tool.moses]\n", "moses.toml": "", "a.py": "x = 1\n"})
    with pytest.raises(ConfigError, match="keep one"):
        Config.discover(tmp_path)


def test_this_repository_declares_its_tests():
    # Moses judged as `src/moses` must find its tests under `tests/`.
    config = Config.discover(REPOSITORY / "src" / "moses")
    assert config.root == REPOSITORY
    assert config.file == REPOSITORY / "pyproject.toml"
    assert config.tests == ["tests/**/*.py"]


# --- keys ---------------------------------------------------------------------

FULL = """
[tool.moses]
source = ["src"]
tests = ["tests/**/*.py"]
exclude = ["scripts/legacy/*"]
disable = [28, 30]

[tool.moses.rules.C12]
violation_threshold = 15

[tool.moses.rules.C25]
allowed = [-1, 0, 1, 2]
"""


def test_every_key_reaches_the_configuration(tmp_path):
    config = Config.from_file(_write(tmp_path, {"pyproject.toml": FULL}) / "pyproject.toml")
    assert config.source == ["src"]
    assert config.tests == ["tests/**/*.py"]
    assert config.excludes == ["scripts/legacy/*"]
    assert (config.is_enabled(28), config.is_enabled(30), config.is_enabled(12)) == (False, False, True)
    assert config.commandments.config_for(12).violation_threshold == 15
    assert config.commandments.config_for(25).allowed == frozenset({-1, 0, 1, 2})
    assert config.commandments.config_for(11) == Config().commandments.config_for(11)  # untouched


def test_a_budget_override_changes_what_is_flagged(tmp_path):
    # A rule override is not decoration: the detector reads it.
    body = "def f(x):\n" + "".join(f"    if x == {i}:\n        return {i}\n" for i in range(40)) + "    return 0\n"
    _write(tmp_path, {"a.py": body, "moses.toml": "[rules.C12]\nviolation_threshold = 100\n"})
    default = [v for v in run(tmp_path).violations if v.commandment == 12]
    relaxed = [v for v in run(tmp_path, Config.discover(tmp_path)).violations if v.commandment == 12]
    assert default and not relaxed


def test_an_integer_is_a_fine_number_where_a_float_is_wanted(tmp_path):
    _write(tmp_path, {"moses.toml": "[rules.C1]\ndepth_budget = 3\n"})
    value = Config.from_file(tmp_path / "moses.toml").commandments.config_for(1).depth_budget
    assert value == 3.0 and isinstance(value, float)


@pytest.mark.parametrize(
    ("table", "named"),
    [
        ("sources = ['src']", "'sources'"),  # a typo is not silently ignored
        ("deep = true", "'deep'"),  # what only the command line decides
        ("[rules.C99]\nviolation_threshold = 1", "'C99'"),
        ("[rules.C012]\nviolation_threshold = 1", "'C012'"),
        ("[rules.C12]\nbudget = 15", "'budget'"),
        ("[rules.C12]\nviolation_threshold = 'high'", "rules.C12.violation_threshold"),
        ("[rules.C12]\nviolation_threshold = 15.5", "rules.C12.violation_threshold"),
        ("[rules.C12]\nviolation_threshold = true", "rules.C12.violation_threshold"),
        ("[rules.C25]\nallowed = [0, 'one']", "rules.C25.allowed"),
        ("disable = [99]", "disable"),
        ("disable = ['C25']", "disable"),
        ("tests = 'tests'", "tests"),
        ("exclude = ['../outside']", "exclude"),
        ("source = ['/etc']", "source"),
    ],
)
def test_a_mistake_is_an_error_naming_the_key_and_the_file(tmp_path, table, named):
    _write(tmp_path, {"moses.toml": table + "\n"})
    with pytest.raises(ConfigError) as error:
        Config.from_file(tmp_path / "moses.toml")
    assert named in str(error.value)
    assert str((tmp_path / "moses.toml").resolve()) in str(error.value)


def test_a_file_that_is_not_toml_is_an_error_naming_it(tmp_path):
    _write(tmp_path, {"moses.toml": "disabled: [11, 13]\n"})  # YAML is no longer read
    with pytest.raises(ConfigError, match="cannot be read as TOML"):
        Config.from_file(tmp_path / "moses.toml")


def test_the_command_line_reports_a_configuration_error_and_exits_2(tmp_path):
    _write(tmp_path, {"moses.toml": "sources = ['src']\n", "a.py": "x = 1\n"})
    result = CliRunner().invoke(main, ["judge", str(tmp_path), "--quiet"])
    assert result.exit_code == 2
    assert "unknown key 'sources'" in result.output
    assert "Traceback" not in result.output


def test_enable_re_enables_a_rule_the_configuration_disabled(tmp_path):
    _write(tmp_path, {"moses.toml": "disable = [11, 13]\n"})
    config = Config.from_file(tmp_path / "moses.toml").with_overrides(enable=[13], disable=[25])
    assert (config.is_enabled(11), config.is_enabled(13), config.is_enabled(25)) == (False, True, False)


def test_a_commandment_minted_for_v3_can_be_disabled_from_the_configuration(tmp_path):
    _write(tmp_path, {"moses.toml": "disable = [32]\n"})
    config = Config.from_file(tmp_path / "moses.toml")
    assert (config.is_enabled(32), config.is_enabled(18)) == (False, True)


# --- the Verdict records the configuration ------------------------------------


def test_the_verdict_names_the_configuration_and_its_content(tmp_path):
    _write(tmp_path, {"pyproject.toml": "[project]\nname = 'p'\n\n[tool.moses]\ndisable = [25]\n", "a.py": "x = 1\n"})
    meta = run(tmp_path, Config.discover(tmp_path)).meta["config"]
    assert meta["file"] == "pyproject.toml"
    assert len(meta["sha256"]) == 64
    assert run(tmp_path).meta["config"] == {"file": None, "sha256": None}


def test_the_content_hash_follows_the_table_not_its_layout(tmp_path):
    # Reformatting or commenting the table, or editing the rest of
    # pyproject.toml, leaves Verdicts comparable; changing a setting does not.
    def digest(text: str, name: str = "pyproject.toml") -> str:
        directory = tmp_path / str(abs(hash((text, name))))
        _write(directory, {name: text})
        return Config.from_file(directory / name).sha256

    plain = digest("[tool.moses]\ndisable = [25, 13]\n")
    assert digest("[project]\nname = 'x'\n[tool.moses]\n# why\ndisable = [\n  25,\n  13,\n]\n") == plain
    assert digest("disable = [25, 13]\n", "moses.toml") == plain
    assert digest("[tool.moses]\ndisable = [25]\n") != plain
