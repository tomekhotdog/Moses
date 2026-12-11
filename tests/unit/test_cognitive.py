"""Cognitive complexity per the SonarSource specification: an `elif` or `else`
costs a flat 1, because a chain is no harder to read at its fourth arm than
its second."""

from __future__ import annotations

import ast
import textwrap

import pytest

from moses.commandments._complexity import cognitive


def _fn(source: str):
    return ast.parse(textwrap.dedent(source)).body[0]


@pytest.mark.parametrize(
    "source, expected",
    [
        ("def f():\n    return 1\n", 0),
        # if +1, three elif +1 each, else +1
        ("""
         def f(x):
             if x == 1:
                 return 1
             elif x == 2:
                 return 2
             elif x == 3:
                 return 3
             elif x == 4:
                 return 4
             else:
                 return 0
         """, 5),
        # an `if` alone inside `else` is a nested if, not an elif: +1, +1, +2
        ("""
         def f(x, y):
             if x:
                 return 1
             else:
                 if y:
                     return 2
         """, 4),
        # for +1, nested if +2
        ("def f(xs):\n    for x in xs:\n        if x:\n            return x\n", 3),
        # ternary +1
        ("def f(x):\n    return 1 if x else 2\n", 1),
        # one boolean sequence +1 on top of the if
        ("def f(a, b, c):\n    if a and b and c:\n        return 1\n", 2),
        # try adds nothing; except +1; if inside except +2
        ("def f():\n    try:\n        g()\n    except E:\n        if h():\n            raise\n", 3),
        # match is one flow break however many cases
        ("def f(x):\n    match x:\n        case 1:\n            return 1\n        case 2:\n            return 2\n", 1),
        # a closure nests what is inside it: if at nesting 1 costs 2
        ("def f():\n    def g(x):\n        if x:\n            return 1\n    return g\n", 2),
    ],
)
def test_cognitive(source, expected):
    assert cognitive(_fn(source)) == expected
