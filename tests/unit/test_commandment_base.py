"""The Commandment base contract: one true extension point, engine-owned Weight."""


def test_all_rules_subclass_commandment():
    from moses.commandments import ALL_COMMANDMENTS
    from moses.commandments.base import Commandment

    assert all(isinstance(c, Commandment) for c in ALL_COMMANDMENTS)


def test_no_rule_declares_its_own_weight():
    from moses.commandments import ALL_COMMANDMENTS

    for c in ALL_COMMANDMENTS:
        assert "weight" not in vars(type(c)), type(c).__name__


def test_rule_contract_attributes_present():
    from moses.commandments import ALL_COMMANDMENTS

    for c in ALL_COMMANDMENTS:
        assert isinstance(c.number, int), type(c).__name__
        assert isinstance(c.name, str) and c.name, type(c).__name__
        assert isinstance(c.RuleConfig, type), type(c).__name__


def test_malformed_rule_fails_at_class_definition():
    import pytest

    from moses.commandments.base import Commandment

    with pytest.raises(TypeError, match="number"):

        class Broken(Commandment):  # missing number/name/RuleConfig
            def evaluate(self, codebase, config):
                raise NotImplementedError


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


def test_a_rule_that_neither_scores_nor_detects_fails_at_class_definition():
    # evaluate has a default for the rules minted for Score v3, which only
    # detect; a rule with neither would silently measure nothing.
    import pytest

    from moses.commandments.base import Commandment

    with pytest.raises(TypeError, match="evaluate or detect"):

        class Idle(Commandment):
            number = 99
            name = "Idle"
            RuleConfig = object
