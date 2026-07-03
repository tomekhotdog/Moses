"""The Commandment base contract: one true extension point, engine-owned Weight."""


def test_all_rules_subclass_commandment():
    from moses.commandments import ALL_COMMANDMENTS
    from moses.commandments.base import Commandment

    assert all(isinstance(c, Commandment) for c in ALL_COMMANDMENTS)


def test_no_rule_declares_its_own_weight():
    from moses.commandments import ALL_COMMANDMENTS

    for c in ALL_COMMANDMENTS:
        assert "weight" not in vars(type(c)), type(c).__name__


def test_verdict_weight_reflects_overridden_weight():
    # The old display bug: the W column showed global WEIGHTS while scoring
    # used CommandmentsConfig — an overridden weight must show up on the result.
    from moses import engine
    from moses.config import Config, CommandmentsConfig

    config = Config(commandments=CommandmentsConfig.default().with_weight(3, 9))
    verdict = engine.run("tests/fixtures/bad_example", config)

    row = next(c for c in verdict.commandments if c.number == 3)
    assert row.weight == 9


def test_error_result_carries_authoritative_weight(monkeypatch):
    from moses import engine
    from moses.commandments.c03_pass_through import PassThrough
    from moses.config import Config

    def boom(self, codebase, config):
        raise RuntimeError("kaboom")

    monkeypatch.setattr(PassThrough, "evaluate", boom)
    config = Config()
    verdict = engine.run("tests/fixtures/bad_example", config)

    row = next(c for c in verdict.commandments if c.number == 3)
    assert row.status == "error"
    assert row.weight == config.commandments.weight_for(3)
