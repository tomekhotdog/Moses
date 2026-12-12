"""The Commandment base contract: one true extension point, ``detect``."""


def test_all_rules_subclass_commandment():
    from moses.commandments import ALL_COMMANDMENTS
    from moses.commandments.base import Commandment

    assert all(isinstance(c, Commandment) for c in ALL_COMMANDMENTS)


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
            def detect(self, codebase, config):
                raise NotImplementedError


def test_a_raising_rule_is_an_error_on_its_row(monkeypatch):
    # One bad rule must not crash the run, nor pass for a clean one.
    from moses import engine
    from moses.commandments.c03_pass_through import PassThrough

    def boom(self, codebase, config):
        raise RuntimeError("kaboom")

    monkeypatch.setattr(PassThrough, "detect", boom)
    verdict = engine.run("tests/fixtures/bad_example")
    row = next(c for c in verdict.commandments if c["number"] == 3)
    assert (row["status"], row["error"], row["score"]) == ("error", "RuntimeError: kaboom", None)
    assert verdict.score is not None


def test_a_rule_that_does_not_detect_fails_at_class_definition():
    # A rule without detect would silently measure nothing.
    import pytest

    from moses.commandments.base import Commandment

    with pytest.raises(TypeError, match="must implement detect"):

        class Idle(Commandment):
            number = 99
            name = "Idle"
            RuleConfig = object
