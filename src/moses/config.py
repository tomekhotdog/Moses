"""Configuration: the CommandmentsConfig and the Config of a run, read from a
``[tool.moses]`` table in ``pyproject.toml`` or from a ``moses.toml``."""

from __future__ import annotations

import hashlib
import json
import re
import tomllib
import typing
from dataclasses import asdict, dataclass, field, fields, replace
from pathlib import Path, PurePosixPath

# Mutation (#20) runs mutmut over the tests: it runs only under --deep.
DEEP_ONLY: frozenset[int] = frozenset({20})


def _default_rule_configs() -> dict:
    # Lazy import: commandments import config, so importing at module level
    # would create a cycle.
    from .commandments import default_rule_configs

    return default_rule_configs()


def _to_jsonable(value):
    if isinstance(value, (set, frozenset)):
        return sorted(value)
    return value


@dataclass(frozen=True)
class CommandmentsConfig:
    """Every Commandment's RuleConfig, by number."""

    configs: dict  # number -> that rule's RuleConfig

    @classmethod
    def default(cls) -> "CommandmentsConfig":
        return cls(configs=_default_rule_configs())

    def config_for(self, number: int):
        return self.configs.get(number)

    def with_config(self, number: int, rule_config) -> "CommandmentsConfig":
        return CommandmentsConfig(configs=self.configs | {number: rule_config})

    def to_dict(self) -> dict:
        return {
            "configs": {
                n: {k: _to_jsonable(v) for k, v in asdict(rc).items()}
                for n, rc in self.configs.items()
            },
        }

    @classmethod
    def from_dict(cls, data: dict) -> "CommandmentsConfig":
        defaults = _default_rule_configs()
        configs = {}
        for n, fields in data.get("configs", {}).items():
            n = int(n)
            if n not in defaults:
                continue  # unknown/stale rule number from another version
            default_rc = defaults[n]
            coerced = {}
            for k, v in fields.items():
                cur = getattr(default_rc, k, None)
                if isinstance(cur, frozenset):
                    coerced[k] = frozenset(v)
                elif isinstance(cur, set):
                    coerced[k] = set(v)
                else:
                    coerced[k] = v
            configs[n] = type(default_rc)(**coerced)
        for n, rc in defaults.items():
            configs.setdefault(n, rc)
        return cls(configs=configs)


class ConfigError(ValueError):
    """A configuration Moses cannot follow. The message names the file and the
    key, so that the user can fix it without reading Moses' source."""


@dataclass
class Config:
    """Runtime configuration for a Moses run. Every Commandment runs unless it
    is disabled; #20 only with ``deep``.

    ``source``, ``tests`` and ``excludes`` are globs relative to ``root``, the
    project root (``loader.matches`` says how they match). An empty ``source``
    judges every file; ``tests`` of ``None`` leaves telling tests apart to the
    file-name guess (``SourceFile.is_test``). ``root`` of ``None`` is the
    judged path itself. ``file`` and ``sha256`` name the configuration read
    and its content, for the Verdict."""

    disabled: set[int] = field(default_factory=set)
    excludes: list[str] = field(default_factory=list)
    deep: bool = False  # runs #20, mutation testing
    commandments: CommandmentsConfig = field(default_factory=CommandmentsConfig.default)
    source: list[str] = field(default_factory=list)
    tests: list[str] | None = None
    root: Path | None = None
    file: Path | None = None
    sha256: str | None = None

    def is_enabled(self, number: int) -> bool:
        if number in self.disabled:
            return False
        return self.deep or number not in DEEP_ONLY

    @classmethod
    def from_file(cls, path: str | Path) -> "Config":
        """The configuration in ``path``: the ``[tool.moses]`` table of a
        ``pyproject.toml``, or the whole of any other TOML file. Its directory
        is the project root."""
        path = Path(path).resolve()
        table = _moses_table(path)
        if table is None:
            raise ConfigError(f"{path}: no [tool.moses] table")
        return _config_from_table(table, path)

    @classmethod
    def discover(cls, judged: str | Path, config_file: str | Path | None = None) -> "Config":
        """The configuration that applies to ``judged``: ``config_file`` when
        given, else the first ``pyproject.toml`` with a ``[tool.moses]`` table
        or ``moses.toml`` found upward from ``judged``, stopping at the git
        work tree's root or the file system's. Without one, the project root is
        the git work tree's root, else ``judged`` itself."""
        judged = Path(judged).resolve()
        start = judged if judged.is_dir() else judged.parent
        if config_file is not None:
            config = cls.from_file(config_file)
            if not judged.is_relative_to(config.root):
                raise ConfigError(
                    f"{config.file}: the judged path {judged} lies outside the project root {config.root}"
                )
            return config
        for directory in (start, *start.parents):
            found = _config_in(directory)
            if found is not None:
                return found
            if (directory / ".git").exists():
                return cls(root=directory)
        return cls(root=start)

    def describe(self) -> dict:
        """The configuration file read, relative to the project root (the
        directory holding it), and the sha256 of its table: two Verdicts
        judged under different configurations are not comparable."""
        return {"file": None if self.file is None else self.file.name, "sha256": self.sha256}

    def with_overrides(
        self,
        enable: list[int] | None = None,
        disable: list[int] | None = None,
        exclude: list[str] | None = None,
        deep: bool | None = None,
    ) -> "Config":
        """``enable`` re-enables a rule the config file disabled."""
        return replace(
            self,
            disabled=(self.disabled - set(enable or [])) | set(disable or []),
            excludes=self.excludes + list(exclude or []),
            deep=self.deep if deep is None else deep,
        )


# --- reading [tool.moses] ---------------------------------------------------

_KEYS = ("disable", "exclude", "rules", "source", "tests")
_RULE = re.compile(r"C(\d+)")


def _read_toml(path: Path) -> dict:
    try:
        return tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as error:
        raise ConfigError(f"{path}: cannot be read as TOML: {error}") from error


def _moses_table(path: Path) -> dict | None:
    """The Moses table of ``path``: ``[tool.moses]`` in a ``pyproject.toml``
    (``None`` when it has none), the whole document of any other file."""
    document = _read_toml(path)
    if path.name != "pyproject.toml":
        return document
    table = document.get("tool", {}).get("moses") if isinstance(document.get("tool"), dict) else None
    if table is not None and not isinstance(table, dict):
        raise ConfigError(f"{path}: [tool.moses] must be a table")
    return table


def _config_in(directory: Path) -> Config | None:
    """The configuration held by ``directory``, if any. A directory that
    configures Moses twice is refused: which one wins would be a guess."""
    pyproject, moses_toml = directory / "pyproject.toml", directory / "moses.toml"
    candidates = [path for path in (pyproject, moses_toml) if path.is_file()]
    tables = {path: table for path in candidates if (table := _moses_table(path)) is not None}
    if len(tables) > 1:
        raise ConfigError(f"{directory}: both pyproject.toml [tool.moses] and moses.toml configure Moses; keep one")
    for path, table in tables.items():
        return _config_from_table(table, path)
    return None


def _config_from_table(table: dict, path: Path) -> Config:
    where = "[tool.moses]" if path.name == "pyproject.toml" else "the top level"
    for key in table:
        if key not in _KEYS:
            raise ConfigError(f"{path}: unknown key {key!r} in {where} (known: {', '.join(_KEYS)})")
    commandments = CommandmentsConfig.default()
    disabled = set()
    for number in _list_of(table, "disable", int, path):
        if number not in commandments.configs:
            raise ConfigError(f"{path}: disable names no Commandment: {number}")
        disabled.add(number)
    for name, overrides in _rules(table, path).items():
        number = int(_RULE.fullmatch(name).group(1))
        commandments = commandments.with_config(
            number, _rule_config(commandments.config_for(number), overrides, f"rules.{name}", path)
        )
    tests = _globs(table, "tests", path) if "tests" in table else None
    return Config(
        disabled=disabled,
        excludes=_globs(table, "exclude", path),
        commandments=commandments,
        source=_globs(table, "source", path),
        tests=tests,
        root=path.parent,
        file=path,
        sha256=hashlib.sha256(json.dumps(table, sort_keys=True).encode("utf-8")).hexdigest(),
    )


def _list_of(table: dict, key: str, kind: type, path: Path) -> list:
    value = table.get(key, [])
    if not isinstance(value, list) or not all(_is_a(item, kind) for item in value):
        raise ConfigError(f"{path}: {key} must be a list of {kind.__name__}, not {value!r}")
    return value


def _globs(table: dict, key: str, path: Path) -> list[str]:
    """Globs are relative to the project root: one that is absolute or climbs
    out of it would judge files outside the project."""
    globs = _list_of(table, key, str, path)
    for glob in globs:
        if not glob or PurePosixPath(glob).is_absolute() or ".." in PurePosixPath(glob).parts:
            raise ConfigError(f"{path}: {key} must hold globs inside the project root, not {glob!r}")
    return globs


def _rules(table: dict, path: Path) -> dict:
    rules = table.get("rules", {})
    if not isinstance(rules, dict):
        raise ConfigError(f"{path}: rules must be a table of [rules.CNN] tables")
    known = CommandmentsConfig.default().configs
    for name, overrides in rules.items():
        rule = _RULE.fullmatch(name)
        if rule is None or int(rule.group(1)) not in known or name != f"C{int(rule.group(1))}":
            raise ConfigError(f"{path}: unknown rule {name!r} in rules (rules are named C1 to C34)")
        if not isinstance(overrides, dict):
            raise ConfigError(f"{path}: rules.{name} must be a table of RuleConfig fields")
    return rules


def _rule_config(default, overrides: dict, key: str, path: Path):
    """``default`` with ``overrides`` applied, each checked against the type
    the RuleConfig declares for it."""
    hints = typing.get_type_hints(type(default))
    names = [f.name for f in fields(default)]
    values = {}
    for name, value in overrides.items():
        if name not in names:
            raise ConfigError(f"{path}: unknown field {name!r} in {key} (known: {', '.join(names)})")
        converted = _converted(value, hints[name])
        if converted is _WRONG:
            raise ConfigError(f"{path}: {key}.{name} must be {_type_name(hints[name])}, not {value!r}")
        values[name] = converted
    return replace(default, **values)


_WRONG = object()


def _is_a(value, kind) -> bool:
    """``value`` as TOML wrote it is a ``kind``: a bool is not a number, and an
    integer is a fine float."""
    if kind is bool:
        return isinstance(value, bool)
    if isinstance(value, bool):
        return False
    if kind is float:
        return isinstance(value, (int, float))
    return isinstance(value, kind)


def _converted(value, hint):
    """``value`` as the type ``hint`` names, or ``_WRONG``."""
    origin, args = typing.get_origin(hint), typing.get_args(hint)
    if origin in (tuple, list, set, frozenset):
        if not isinstance(value, list):
            return _WRONG
        kind = args[0] if args else object
        items = [_converted(item, kind) for item in value]
        return _WRONG if any(item is _WRONG for item in items) else origin(items)
    if hint is object:
        return value
    if not _is_a(value, hint):
        return _WRONG
    return float(value) if hint is float else value


def _type_name(hint) -> str:
    origin, args = typing.get_origin(hint), typing.get_args(hint)
    if origin is not None:
        return f"a list of {_type_name(args[0]) if args else 'values'}"
    return {bool: "a boolean", int: "an integer", float: "a number", str: "a string"}.get(hint, str(hint))
