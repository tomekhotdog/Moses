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
    # Sized to a Budget of 3 levels, whatever default the Benchmark sets.
    found = ShallowNesting().detect(codebase, ShallowNesting.RuleConfig(violation_threshold=3))
    assert [(v.symbol, v.reason, v.line, v.end_line, v.detail) for v in found] == [
        ("deep", "too_deep", 1, 5, {"depth": 3})
    ]


def test_nothing_to_look_at_is_not_measured(make_codebase):
    codebase = make_codebase({"a.py": "X = 1\n"})
    assert FewParameters().detect(codebase, FewParameters.RuleConfig()) is None
    assert ShallowNesting().detect(codebase, ShallowNesting.RuleConfig()) is None


def test_every_kind_of_parameter_counts_and_methods_are_named_by_class(make_codebase):
    codebase = make_codebase({
        "a.py": """
            class K:
                @classmethod
                def build(cls, a, *, b, c, d):
                    return a

            async def spread(a, *args, b=1, **kwargs):
                return a
        """,
    })
    found = FewParameters().detect(codebase, FewParameters.RuleConfig())
    assert [(v.symbol, v.detail) for v in found] == [
        ("K.build", {"params": 4}),
        ("spread", {"params": 4}),
    ]


def test_the_thresholds_are_configurable(make_codebase):
    codebase = make_codebase({
        "a.py": """
            def three(a, b, c):
                for x in a:
                    if x:
                        return x
        """,
    })
    assert FewParameters().detect(codebase, FewParameters.RuleConfig(violation_threshold=3))
    assert ShallowNesting().detect(codebase, ShallowNesting.RuleConfig(violation_threshold=2))


def test_a_wide_closure_is_flagged_on_its_own_span(make_codebase):
    # The Tablet attributes it to the holder through the closure's def line.
    codebase = make_codebase({
        "a.py": """
            def holder():
                x = 1

                def inner(a, b, c, d):
                    return a

                return inner
        """,
    })
    found = FewParameters().detect(codebase, FewParameters.RuleConfig())
    assert [(v.symbol, v.line, v.end_line) for v in found] == [("holder.inner", 4, 5)]


def test_an_elif_chain_is_not_nesting(make_codebase):
    # The retired v2 rule charged each `elif` a level; four arms read as flat code.
    codebase = make_codebase({
        "a.py": """
            def dispatch(x):
                if x == 1:
                    return "a"
                elif x == 2:
                    return "b"
                elif x == 3:
                    return "c"
                elif x == 4:
                    return "d"
                return None
        """,
    })
    assert ShallowNesting().detect(codebase, ShallowNesting.RuleConfig()) == []
