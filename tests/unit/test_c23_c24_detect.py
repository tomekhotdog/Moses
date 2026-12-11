"""#23 flags a local declared long before it is needed: the reader carries it
through code that does not use it. #24 flags a local given a new value after
it already had one: what it holds now depends on which lines ran."""

from __future__ import annotations

import pytest

from moses.commandments.c23_narrow_scope import NarrowScope
from moses.commandments.c24_immutability import Immutability


def _run(rule_class, make_codebase, source, **config):
    rule = rule_class()
    found = rule.detect(make_codebase({"a.py": source}), rule.RuleConfig(**config))
    return found if found is None else [(v.reason, v.symbol, v.line, v.end_line, v.detail) for v in found]


def _steps(count: int, indent: str = "    ") -> str:
    return "".join(f"{indent}step{i} = work({i})\n" for i in range(count))


# --- #23 ------------------------------------------------------------------


def test_a_local_live_past_the_budget_is_flagged_where_it_is_bound(make_codebase):
    source = "def report(rows):\n    header = title(rows)\n" + _steps(10) + "    return header\n"
    assert _run(NarrowScope, make_codebase, source) == [
        ("declared_far_from_use", "report", 2, 2, {"name": "header", "live_range": 11})
    ]


def test_a_local_live_within_the_budget_is_not(make_codebase):
    source = "def report(rows):\n    header = title(rows)\n" + _steps(9) + "    return header\n"
    assert _run(NarrowScope, make_codebase, source) == []


def test_the_live_range_is_counted_in_statements_not_lines(make_codebase):
    wrapped = "".join(f"    step{i} = work(\n        {i},\n    )\n" for i in range(9))
    source = "def report(rows):\n    header = title(rows)\n" + wrapped + "    return header\n"
    assert _run(NarrowScope, make_codebase, source) == []


def test_the_first_read_definition_measures_the_gap_before_the_first_use(make_codebase):
    # Kept for comparison: a local used at once and again at the end is
    # close to its first use, but alive throughout.
    early = (
        "def report(rows):\n    header = title(rows)\n    show(header)\n" + _steps(12)
        + "    return header\n"
    )
    late = "def report(rows):\n    header = title(rows)\n" + _steps(10) + "    return header\n"
    assert _run(NarrowScope, make_codebase, early, measure="first_read") == []
    assert [d for *_rest, d in _run(NarrowScope, make_codebase, late, measure="first_read")] == [
        {"name": "header", "gap": 11}
    ]
    assert [d for *_rest, d in _run(NarrowScope, make_codebase, early)] == [{"name": "header", "live_range": 14}]


@pytest.mark.parametrize("late_read", ["[header + r for r in rows]", "lambda: header"])
def test_a_read_inside_a_comprehension_or_closure_is_a_use(make_codebase, late_read):
    source = "def report(rows):\n    header = title(rows)\n" + _steps(12) + f"    return {late_read}\n"
    assert [d["name"] for *_rest, d in _run(NarrowScope, make_codebase, source)] == ["header"]


def test_a_closure_writing_the_local_through_nonlocal_uses_it(make_codebase):
    source = (
        "def report(rows):\n    seen = False\n" + _steps(12)
        + "    def mark():\n        nonlocal seen\n        seen = True\n    return mark\n"
    )
    assert [d["name"] for *_rest, d in _run(NarrowScope, make_codebase, source)] == ["seen"]
    # guard: without nonlocal the closure's seen is its own, and the outer
    # one is never used again
    own = source.replace("        nonlocal seen\n", "")
    assert _run(NarrowScope, make_codebase, own) == []


def test_a_parameter_is_not_a_local_declared_in_the_body(make_codebase):
    source = "def report(header):\n" + _steps(12) + "    return header\n"
    assert _run(NarrowScope, make_codebase, source) == []


def test_a_codebase_without_a_local_is_not_measured(make_codebase):
    assert _run(NarrowScope, make_codebase, "def f(a):\n    return a\n") is None
    assert _run(NarrowScope, make_codebase, "def f(a):\n    b = a\n    return b\n") == []


# --- #24 ------------------------------------------------------------------


def test_a_second_plain_assignment_is_flagged_on_its_own_statement(make_codebase):
    source = """
        def total(lines):
            amount = 0
            for line in lines:
                amount = (
                    amount + line
                )
            return amount
    """
    assert _run(Immutability, make_codebase, source) == [
        ("reassigned_local", "total", 4, 6, {"names": ["amount"]})
    ]


def test_one_assignment_in_a_loop_body_binds_a_fresh_value_each_pass(make_codebase):
    source = """
        def doubled(lines):
            for line in lines:
                amount = line * 2
                emit(amount)
    """
    assert _run(Immutability, make_codebase, source) == []


def test_a_global_is_not_a_local(make_codebase):
    source = """
        def reset():
            global STATE
            fresh = {}
            STATE = None
            STATE = fresh
    """
    assert _run(Immutability, make_codebase, source) == []
    # guard: the same two assignments to a local
    assert len(_run(Immutability, make_codebase, source.replace("            global STATE\n", ""))) == 1


def test_an_augmented_assignment_is_not_a_plain_one(make_codebase):
    source = """
        def total(lines):
            amount = 0
            for line in lines:
                amount += line
            return amount
    """
    assert _run(Immutability, make_codebase, source) == []


def test_unpacking_rebinds_each_name(make_codebase):
    source = """
        def fib(n):
            a, b = 0, 1
            for _ in range(n):
                a, b = b, a + b
            return a
    """
    assert _run(Immutability, make_codebase, source) == [
        ("reassigned_local", "fib", 4, 4, {"names": ["a", "b"]})
    ]


@pytest.mark.parametrize(
    "body",
    [
        # two arms of one if, an elif chain
        "if flag:\n    label = 'a'\nelif other:\n    label = 'b'\nelse:\n    label = 'c'\n",
        # two cases of one match
        "match flag:\n    case 1:\n        label = 'a'\n    case _:\n        label = 'b'\n",
        # two handlers of one try, and a handler against the else
        "try:\n    go()\nexcept KeyError:\n    label = 'a'\nexcept ValueError:\n    label = 'b'\n"
        "else:\n    label = 'c'\n",
        # a branch that returns does not reach what follows
        "if flag:\n    label = 'a'\n    return label\nlabel = 'b'\n",
    ],
)
def test_assignments_on_paths_that_exclude_each_other_are_not_reassignments(make_codebase, body):
    source = "def pick(flag, other):\n" + "".join(f"    {line}\n" for line in body.splitlines()) + "    return label\n"
    assert _run(Immutability, make_codebase, source) == []


@pytest.mark.parametrize(
    "body",
    [
        "label = 'a'\nif flag:\n    label = 'b'\n",
        "try:\n    label = go()\nexcept KeyError:\n    label = 'b'\n",
        "if flag:\n    label = 'a'\n    log(label)\nlabel = 'b'\n",
        "for x in other:\n    if flag:\n        label = 'a'\n        continue\n    label = 'b'\n",
    ],
)
def test_assignments_on_one_path_are_reassignments(make_codebase, body):
    source = "def pick(flag, other):\n" + "".join(f"    {line}\n" for line in body.splitlines()) + "    return label\n"
    assert [(r, d) for r, _s, _l, _e, d in _run(Immutability, make_codebase, source)] == [
        ("reassigned_local", {"names": ["label"]})
    ]


def test_a_nested_function_binds_its_own_locals(make_codebase):
    source = """
        def outer():
            value = 1
            def inner():
                value = 2
                return value
            return value, inner
    """
    assert _run(Immutability, make_codebase, source) == []


def test_a_codebase_without_a_plain_assignment_is_not_measured(make_codebase):
    assert _run(Immutability, make_codebase, "def f(a):\n    return a\n") is None
    assert _run(Immutability, make_codebase, "def f(a):\n    b = a\n    return b\n") == []
