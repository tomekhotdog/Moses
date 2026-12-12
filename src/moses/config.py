"""Configuration: the CommandmentsConfig and the Config of a run."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from pathlib import Path

import yaml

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


@dataclass
class Config:
    """Runtime configuration for a Moses run. Every Commandment runs unless it
    is disabled; #20 only with ``deep``."""

    disabled: set[int] = field(default_factory=set)
    excludes: list[str] = field(default_factory=list)
    deep: bool = False  # runs #20, mutation testing
    jscpd_path: str | None = None  # external duplication tool for #16
    mutmut_path: str | None = None  # override binary for #20
    commandments: CommandmentsConfig = field(default_factory=CommandmentsConfig.default)

    def is_enabled(self, number: int) -> bool:
        if number in self.disabled:
            return False
        return self.deep or number not in DEEP_ONLY

    @classmethod
    def from_file(cls, path: str | Path) -> "Config":
        data = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
        cfg = cls()
        if "enabled" in data:
            # An explicit list is the whole list: every other rule is disabled.
            numbers = set(cfg.commandments.configs)
            cfg.disabled = numbers - {int(n) for n in data["enabled"]}
        if "disabled" in data:
            cfg.disabled |= {int(n) for n in data["disabled"]}
        if "excludes" in data:
            cfg.excludes = list(data["excludes"])
        if "deep" in data:
            cfg.deep = bool(data["deep"])
        if "jscpd_path" in data:
            cfg.jscpd_path = data["jscpd_path"]
        if "mutmut_path" in data:
            cfg.mutmut_path = data["mutmut_path"]
        return cfg

    def with_overrides(
        self,
        enable: list[int] | None = None,
        disable: list[int] | None = None,
        exclude: list[str] | None = None,
        deep: bool | None = None,
    ) -> "Config":
        """``enable`` re-enables a rule the config file disabled."""
        return Config(
            disabled=(self.disabled - set(enable or [])) | set(disable or []),
            excludes=self.excludes + list(exclude or []),
            deep=self.deep if deep is None else deep,
            jscpd_path=self.jscpd_path,
            mutmut_path=self.mutmut_path,
            commandments=self.commandments,
        )
