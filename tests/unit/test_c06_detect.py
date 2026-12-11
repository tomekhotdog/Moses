"""#6 flags a function whose callers must handle more than one kind of
outcome without having been told: sometimes a value and sometimes an undeclared
None, or a wide choice of exceptions.
A guard clause that raises one error is not a failure mode to define away."""

from __future__ import annotations

from moses.commandments.c06_define_errors_out import DefineErrorsOut


def _found(make_codebase, source, **overrides):
    config = DefineErrorsOut.RuleConfig(**overrides)
    return DefineErrorsOut().detect(make_codebase({"a.py": source}), config)


def test_a_function_that_returns_a_value_or_none_is_flagged(make_codebase):
    source = """
        def find(xs, k):
            for x in xs:
                if x == k:
                    return x
            return None

        def first(xs):
            if not xs:
                return
            return xs[0]
    """
    found = _found(make_codebase, source)
    assert [(v.symbol, v.reason, v.line, v.end_line) for v in found] == [
        ("find", "mixed_none_return", 1, 5),
        ("first", "mixed_none_return", 7, 10),
    ]


def test_a_declared_optional_is_a_contract_not_a_surprise(make_codebase):
    source = """
        from typing import Optional

        def find(xs, k) -> int | None:
            for x in xs:
                if x == k:
                    return x
            return None

        def first(xs) -> Optional[int]:
            if not xs:
                return None
            return xs[0]

        def last(xs) -> "int | None":
            if not xs:
                return None
            return xs[-1]

        def lying(xs) -> int:
            if not xs:
                return None
            return xs[0]

        def nones(xs) -> list[None]:
            if not xs:
                return None
            return [None]

        def named(xs) -> "NotNone":
            if not xs:
                return None
            return xs[0]
    """
    found = _found(make_codebase, source)
    assert [(v.symbol, v.reason) for v in found] == [
        ("lying", "mixed_none_return"),
        ("nones", "mixed_none_return"),
        ("named", "mixed_none_return"),
    ]


def test_passing_a_missing_argument_through_is_not_a_failure_mode(make_codebase):
    source = """
        def sign(x):
            if x is None:
                return None
            return (x > 0) - (x < 0)

        def lookup(table, key):
            if key is None:
                return None
            if key not in table:
                return None
            return table[key]
    """
    found = _found(make_codebase, source)
    assert [(v.symbol, v.reason) for v in found] == [("lookup", "mixed_none_return")]


def test_re_raising_a_caught_exception_is_not_a_new_kind_of_failure(make_codebase):
    source = """
        def retry(call):
            last = None
            try:
                return call()
            except OSError as error:
                last = error
                raise error
            if last:
                raise last
            raise ValueError("no attempt")
            raise KeyError("unreachable")
    """
    assert _found(make_codebase, source) == []


def test_a_wide_raise_surface_is_flagged_at_the_budget(make_codebase):
    source = """
        def parse(x):
            if x is None:
                raise TypeError("none")
            if x < 0:
                raise ValueError("negative")
            if x > 9:
                raise OverflowError
            return x
    """
    (violation,) = _found(make_codebase, source)
    assert (violation.reason, violation.symbol) == ("wide_raise_surface", "parse")
    assert violation.detail == {"raises": ["OverflowError", "TypeError", "ValueError"]}
    assert _found(make_codebase, source, raise_budget=4) == []


def test_guard_clauses_and_plain_functions_are_not_flagged(make_codebase):
    source = """
        def guarded(x):
            if x is None:
                raise ValueError("x is required")
            if x < 0:
                raise ValueError("x must not be negative")
            return x * 2

        def procedure(xs):
            if not xs:
                return
            xs.clear()

        def stream(xs):
            for x in xs:
                if x is None:
                    return
                yield x
    """
    assert _found(make_codebase, source) == []


def test_a_nested_function_is_judged_on_its_own(make_codebase):
    source = """
        def outer(xs):
            def pick(x):
                if x:
                    return x
                return None
            return [pick(x) for x in xs]
    """
    found = _found(make_codebase, source)
    assert [(v.symbol, v.reason) for v in found] == [("outer.pick", "mixed_none_return")]


def test_no_function_is_not_measured(make_codebase):
    assert _found(make_codebase, "X = 1\n") is None
