"""Function mass (CC·√SLOC) is what the Complexity Tablet shares out; it has to
be computed per function, never keyed by a bare name."""

from __future__ import annotations

import ast
import math
import textwrap

import pytest

from moses.commandments._complexity import cyclomatic, function_masses, top_level_defs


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
        ("def f(x):\n    match x:\n        case 1:\n            return 1\n        case 2:\n            return 2\n        case _:\n            return 3\n", 4),
        ("def f(x):\n    return 1 if x else 2\n", 2),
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
