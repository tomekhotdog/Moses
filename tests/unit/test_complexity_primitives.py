"""Function mass (CC·√statements) is what the Complexity Tablet shares out; it has to
be computed per function, never keyed by a bare name."""

from __future__ import annotations

import ast
import math
import textwrap

import pytest

from moses.commandments._complexity import (
    cyclomatic,
    function_masses,
    statements,
    top_level_defs,
)


def _fn(source: str):
    return ast.parse(textwrap.dedent(source)).body[0]


@pytest.mark.parametrize(
    "source, expected",
    [
        ("def f():\n    return 1\n", 1),
        ("def f(a, b):\n    if a and b:\n        return 1\n", 3),
        ("def f(xs):\n    for x in xs:\n        if x:\n            return x\n", 3),
        ("def f(xs):\n    return [x for x in xs if x]\n", 3),
        ("def f():\n    try:\n        g()\n    except A:\n        pass\n    except B:\n        pass\n", 3),
        # the wildcard arm is the default path, like `else`: three outcomes, two decisions
        ("def f(x):\n    match x:\n        case 1:\n            return 1\n        case 2:\n            return 2\n        case _:\n            return 3\n", 3),
        ("def f(x):\n    match x:\n        case 1:\n            return 1\n        case 2:\n            return 2\n", 3),
        ("def f(x):\n    return 1 if x else 2\n", 2),
        ("def f(a, b, c):\n    return a or b or c\n", 3),
        ("def f(x):\n    while x:\n        x -= 1\n", 2),
        ("async def f(xs):\n    async for x in xs:\n        pass\n", 2),
        ("def f(x):\n    assert x\n", 2),
        # a closure is part of the function that holds it
        ("def f():\n    def g(x):\n        if x:\n            return 1\n    return g\n", 2),
        # the signature is not the body: a default or a decorator adds no path
        ("@deco(a if b else c)\ndef f(x=1 if y else 2):\n    return x\n", 1),
    ],
)
def test_cyclomatic(source, expected):
    assert cyclomatic(_fn(source)) == expected


def test_top_level_defs_names_methods_and_skips_closures():
    tree = ast.parse(textwrap.dedent(
        """
        def outer():
            def closure():
                return 1
            return closure

        class A:
            def m(self):
                return 1

            class B:
                def n(self):
                    return 2

        if True:
            def conditional():
                return 3
        """
    ))
    assert [name for name, _ in top_level_defs(tree)] == ["outer", "A.m", "A.B.n", "conditional"]


def test_function_masses_carry_mass_and_ignore_blank_lines(make_codebase):
    codebase = make_codebase({
        "a.py": """
            def f(a):
                if a:

                    return 1

                return 2
        """,
    })
    (unit,) = function_masses(codebase)
    assert (unit.file, unit.lines) == ("a.py", (1,))
    assert unit.mass == pytest.approx(2 * math.sqrt(4))


def test_every_function_gets_its_own_mass_and_unparsable_files_are_skipped(make_codebase):
    codebase = make_codebase({
        "a.py": """
            X = 1

            def one():
                return 1

            async def two(a):
                if a:
                    return 2
                return 3
        """,
        "broken.py": "def (:\n",
    })
    masses = function_masses(codebase)
    assert [(m.file, m.lines) for m in masses] == [("a.py", (3,)), ("a.py", (6,))]
    assert [m.mass for m in masses] == [pytest.approx(1 * math.sqrt(2)), pytest.approx(2 * math.sqrt(4))]


def test_a_closure_belongs_to_the_mass_of_the_function_that_holds_it(make_codebase):
    # A Violation on the closure alone must still flag real mass.
    codebase = make_codebase({
        "a.py": """
            def outer():
                x = 1

                def inner(a, b, c, d, e):
                    return a

                return inner
        """,
    })
    (mass,) = function_masses(codebase)
    assert mass.lines == (1, 4)


def test_statements_are_the_def_and_everything_under_it_but_docstrings():
    function = ast.parse(textwrap.dedent(
        '''
        def f(xs):
            """Doc."""
            total = 0
            for x in xs:
                if x:
                    total += 1

            def inner():
                """Doc."""
                return total

            return inner
        '''
    )).body[0]
    # def, total, for, if, +=, def inner, return total, return inner
    assert statements(function) == 8


@pytest.mark.parametrize(
    "restyled",
    [
        """
        def f(a, b):
            if a and b:
                return [a, b]
            return []
        """,
        # the same program with its comments, blank lines and wrapping changed
        """
        def f(a,
              b):
            # why

            if (a and
                    b):
                return [
                    a,
                    b,
                ]

            return []  # nothing
        """,
    ],
)
def test_mass_does_not_depend_on_layout_or_comments(make_codebase, restyled):
    (mass,) = function_masses(make_codebase({"a.py": restyled}))
    assert mass.mass == pytest.approx(3 * math.sqrt(4))


def test_a_string_left_alone_in_a_body_is_not_a_statement():
    # It does nothing wherever it stands; shares leave it out, so mass must too.
    function = ast.parse(textwrap.dedent(
        '''
        async def f(x):
            total = 0
            """A note in the middle."""
            class Inner:
                """Doc."""
                y = 1
            return total
        '''
    )).body[0]
    # def, total, class, y, return
    assert statements(function) == 5
