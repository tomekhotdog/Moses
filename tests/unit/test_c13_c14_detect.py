"""#13 and #14 flag the function that breaks the Budget, with its Span."""

from __future__ import annotations

from moses.commandments.c13_few_parameters import FewParameters
from moses.commandments.c14_shallow_nesting import ShallowNesting


def test_wide_function_is_flagged_and_narrow_one_is_not(make_codebase):
    codebase = make_codebase({
        "a.py": """
            def wide(a, b, c, d):
                return a

            def narrow(a, b, c):
                return a

            class K:
                def __init__(self, a, b, c, d, e):
                    self.a = a

                def method(self, a, b, c):
                    return a
        """,
    })
    found = FewParameters().detect(codebase, FewParameters.RuleConfig())
    assert [(v.symbol, v.reason, v.line, v.end_line, v.detail) for v in found] == [
        ("wide", "too_many_parameters", 1, 2, {"params": 4})
    ]


def test_deep_function_is_flagged_and_shallow_one_is_not(make_codebase):
    codebase = make_codebase({
        "a.py": """
            def deep(xs):
                for x in xs:
                    if x:
                        with x:
                            return x

            def shallow(xs):
                for x in xs:
                    if x:
                        return x
        """,
    })
    found = ShallowNesting().detect(codebase, ShallowNesting.RuleConfig())
    assert [(v.symbol, v.reason, v.line, v.end_line, v.detail) for v in found] == [
        ("deep", "too_deep", 1, 5, {"depth": 3})
    ]


def test_nothing_to_look_at_is_not_measured(make_codebase):
    codebase = make_codebase({"a.py": "X = 1\n"})
    assert FewParameters().detect(codebase, FewParameters.RuleConfig()) is None
    assert ShallowNesting().detect(codebase, ShallowNesting.RuleConfig()) is None
