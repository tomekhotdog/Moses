"""#32 flags code that defends against things it has no reason to expect:
the checks bury the path that matters and hide the failures worth seeing."""

from __future__ import annotations

from moses.commandments import ALL_COMMANDMENTS, PREVIEW_COMMANDMENTS
from moses.commandments.c32_defensive_noise import DefensiveNoise
from moses.config import Config
from moses.engine import run

TRY_HEAVY = """
def load(path):
    try:
        text = read(path)
    except OSError:
        raise LoadError(path)
    try:
        data = parse(text)
    except ValueError:
        raise LoadError(path)
    try:
        return build(data)
    except KeyError:
        raise LoadError(path)
"""


def _found(make_codebase, source, **overrides):
    config = DefensiveNoise.RuleConfig(**overrides)
    return DefensiveNoise().detect(make_codebase({"a.py": source}), config)


def test_a_function_with_three_try_statements_is_flagged_whole(make_codebase):
    (violation,) = _found(make_codebase, TRY_HEAVY)
    assert (violation.reason, violation.symbol) == ("try_heavy", "load")
    assert (violation.line, violation.end_line) == (1, 13)
    assert violation.detail == {"tries": 3}
    assert _found(make_codebase, TRY_HEAVY, try_budget=4) == []


def test_a_try_that_only_cleans_up_is_not_defensive(make_codebase):
    source = TRY_HEAVY + """
def tidy(a, b, c):
    try:
        a.use()
    finally:
        a.close()
    try:
        b.use()
    finally:
        b.close()
    try:
        c.use()
    finally:
        c.close()
"""
    assert [v.symbol for v in _found(make_codebase, source)] == ["load"]


def test_a_try_inside_a_nested_function_counts_for_that_function(make_codebase):
    source = """
        def outer(path):
            try:
                a = read(path)
            except OSError:
                raise LoadError(path)
            try:
                b = parse(a)
            except ValueError:
                raise LoadError(path)

            def later():
                try:
                    return build(b)
                except KeyError:
                    raise LoadError(path)

            return later
    """
    assert _found(make_codebase, source) == []


def test_a_chain_of_gets_with_empty_defaults_is_flagged_once(make_codebase):
    source = """
        def city(user):
            return (
                user.get("address", {})
                .get("geo", dict())
                .get("city")
            )

        def plain(user):
            return user.get("address", {}), user.get("name", "").strip()
    """
    (violation,) = _found(make_codebase, source)
    assert (violation.reason, violation.symbol) == ("chained_get", "city")
    assert (violation.line, violation.end_line) == (3, 5)


def test_an_isinstance_ladder_is_flagged_at_three_arms(make_codebase):
    source = """
        def render(value):
            if isinstance(value, str):
                return value
            elif isinstance(value, bytes):
                return value.decode()
            elif not isinstance(value, (list, tuple)) and value:
                return repr(value)
            else:
                return ", ".join(value)

        def two(value):
            if isinstance(value, str):
                return value
            elif isinstance(value, bytes):
                return value.decode()
            return repr(value)
    """
    (violation,) = _found(make_codebase, source)
    assert (violation.reason, violation.symbol) == ("isinstance_ladder", "render")
    assert (violation.line, violation.end_line) == (2, 9)
    assert violation.detail == {"arms": 3}
    assert _found(make_codebase, source, ladder_budget=4) == []


def test_no_parsable_file_is_not_measured(make_codebase):
    assert _found(make_codebase, "def broken(:\n") is None
    assert _found(make_codebase, "X = 1\n") == []


def _tablet_rows(verdict, name):
    (tablet,) = [t for t in verdict.tablets if t.name == name]
    return [row["number"] for row in tablet.commandments]


def test_a_preview_commandment_joins_its_tablet_and_stays_out_of_the_v2_score(tmp_path):
    # The Score in use must not move while Score v3 is a preview.
    (tmp_path / "a.py").write_text(TRY_HEAVY, encoding="utf-8")
    verdict = run(tmp_path)
    assert 32 in _tablet_rows(verdict, "ErrorHandling")
    assert [v.reason for v in verdict.violations if v.commandment == 32] == ["try_heavy"]
    assert 32 not in {result.number for result in verdict.commandments}
    assert not {c.number for c in ALL_COMMANDMENTS} & {c.number for c in PREVIEW_COMMANDMENTS}


def test_a_preview_commandment_can_be_disabled(tmp_path):
    (tmp_path / "a.py").write_text(TRY_HEAVY, encoding="utf-8")
    verdict = run(tmp_path, Config().with_overrides(disable=[32]))
    assert 32 not in _tablet_rows(verdict, "ErrorHandling")


def test_an_explicit_enabled_list_in_a_config_file_is_the_whole_list(tmp_path):
    config_file = tmp_path / "moses.yaml"
    config_file.write_text("enabled: [18]\n", encoding="utf-8")
    assert Config.from_file(config_file).detects(32) is False
    config_file.write_text("enabled: [18, 32]\n", encoding="utf-8")
    assert Config.from_file(config_file).detects(32) is True
    config_file.write_text("disabled: [32]\n", encoding="utf-8")
    config = Config.from_file(config_file)
    assert (config.detects(32), config.detects(18)) == (False, True)
