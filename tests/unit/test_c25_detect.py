"""#25 flags a bare number in the logic: the reader sees 86400 and has to work
out that it is a day in seconds, and the next person to change it has to
find every other copy."""

from __future__ import annotations

import pytest

from moses.commandments.c25_magic_numbers import NoMagicNumbers


def _run(make_codebase, source, **config):
    rule = NoMagicNumbers()
    found = rule.detect(make_codebase({"a.py": source}), rule.RuleConfig(**config))
    return found if found is None else [(v.reason, v.symbol, v.line, v.end_line, v.detail) for v in found]


def test_each_statement_holding_magic_numbers_is_one_violation_on_its_own_lines(make_codebase):
    source = """
        def expires(created, kind):
            if kind == 7:
                return created + 86400 * 30
            return created + (
                3600
            )
    """
    assert _run(make_codebase, source) == [
        ("magic_number", "expires", 2, 2, {"values": [7]}),
        ("magic_number", "expires", 3, 3, {"values": [86400, 30]}),
        ("magic_number", "expires", 4, 6, {"values": [3600]}),
    ]


def test_negative_and_float_literals_are_numbers_too(make_codebase):
    source = "def scale(x):\n    return x * 0.5 - -3 + -1\n"
    assert _run(make_codebase, source) == [("magic_number", "scale", 2, 2, {"values": [0.5, -3]})]


def test_allowed_values_and_booleans_are_not_magic(make_codebase):
    source = "def step(x):\n    return x * 1 + 0 - 1, True, -1\n"
    assert _run(make_codebase, source) == []
    assert _run(make_codebase, source, allowed=frozenset({0})) == [
        ("magic_number", "step", 2, 2, {"values": [1, 1, -1]})
    ]


@pytest.mark.parametrize(
    "source",
    [
        # a module-level constant names its number
        "SECONDS_PER_DAY = 86400\nLIMITS = {'read': 5, 'write': (10, 20)}\n",
        "timeout: float = 2.5\n",
        # so does a class-level one
        "class Retry:\n    MAX_ATTEMPTS = 5\n    backoff: float = 0.25\n",
    ],
)
def test_a_number_being_named_is_not_magic(make_codebase, source):
    assert _run(make_codebase, source + "def f():\n    return 1\n") == []


def test_a_lowercase_unannotated_assignment_does_not_name_a_constant(make_codebase):
    source = "timeout = 30\n\ndef wait(x):\n    limit = 5\n    LIMIT = 5\n    return x\n"
    assert [(symbol, line) for _r, symbol, line, _e, _d in _run(make_codebase, source)] == [
        ("", 1),
        ("wait", 4),
        ("wait", 5),
    ]


def test_a_parameter_default_is_the_function_naming_its_number(make_codebase):
    source = "def fetch(url, timeout=30, *, retries=Retry(3)):\n    return url\n"
    assert _run(make_codebase, source) == []


def test_keyword_arguments_of_a_framework_field_configure_it(make_codebase):
    source = """
        class Order(models.Model):
            name = models.CharField(max_length=100)
            price = models.DecimalField(12, decimal_places=2)
    """
    # the positional 12 is not named by anything
    assert _run(make_codebase, source) == [("magic_number", "Order", 3, 3, {"values": [12]})]


def test_range_arguments_and_slice_bounds_are_counting_not_magic(make_codebase):
    source = """
        def pairs(items):
            for i in range(2, 10, 2):
                yield items[i:i + 3], items[::2], items[-2:]
            return items[5]
    """
    assert _run(make_codebase, source) == [("magic_number", "pairs", 4, 4, {"values": [5]})]


def test_a_codebase_without_a_statement_is_not_measured(make_codebase):
    assert _run(make_codebase, '"""Only a docstring."""\n') is None
    assert _run(make_codebase, "X = 1\n") == []
