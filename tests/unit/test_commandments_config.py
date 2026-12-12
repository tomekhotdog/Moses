"""CommandmentsConfig: every Commandment's RuleConfig, by number."""

from __future__ import annotations

import json

from moses.commandments import ALL_COMMANDMENTS
from moses.commandments.c13_few_parameters import RuleConfig as C13
from moses.config import CommandmentsConfig


def test_default_covers_every_rule():
    cc = CommandmentsConfig.default()
    assert set(cc.configs) == {cmd.number for cmd in ALL_COMMANDMENTS}


def test_config_for():
    assert isinstance(CommandmentsConfig.default().config_for(13), C13)


def test_with_config_is_immutable_update():
    cc = CommandmentsConfig.default()
    cc2 = cc.with_config(13, C13(violation_threshold=9))
    assert cc.config_for(13).violation_threshold == 4
    assert cc2.config_for(13).violation_threshold == 9


def test_to_from_dict_roundtrip():
    cc = CommandmentsConfig.default().with_config(13, C13(violation_threshold=9))
    back = CommandmentsConfig.from_dict(json.loads(json.dumps(cc.to_dict())))
    assert back.config_for(13).violation_threshold == 9
    assert back.configs == cc.configs  # incl. c25's frozenset field surviving JSON


def test_from_dict_skips_unknown_rule_numbers():
    data = CommandmentsConfig.default().to_dict()
    data["configs"]["999"] = {"bogus": 1}
    assert 999 not in CommandmentsConfig.from_dict(data).configs


def test_engine_threads_master_overrides(fixtures_dir):
    from moses.config import Config
    from moses.engine import run

    def row13(verdict):
        return next(c for c in verdict.commandments if c["number"] == 13)

    base = run(fixtures_dir / "bad_example")
    cfg = Config()
    cfg.commandments = cfg.commandments.with_config(13, C13(violation_threshold=1))
    tuned = run(fixtures_dir / "bad_example", cfg)
    assert row13(tuned)["violation_count"] > row13(base)["violation_count"]
    assert row13(tuned)["score"] < row13(base)["score"]
