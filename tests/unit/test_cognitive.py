"""Cognitive complexity per the SonarSource specification: an `elif` or `else`
costs a flat 1, because a chain is no harder to read at its fourth arm than
its second."""

from __future__ import annotations

import ast
import textwrap

import pytest

from moses.commandments._complexity import cognitive, nesting_depth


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
        ("def f(y):\n    def g(x):\n        if x:\n            return 1\n    return g(y)\n", 2),
        # ...unless the function is only a wrapper around it (the decorator idiom)
        ("def f():\n    def g(x):\n        if x:\n            return 1\n    return g\n", 1),
        # `with` is not a nesting structure for cognitive load
        ("def f(p):\n    with open(p) as h:\n        if h:\n            return 1\n", 1),
        # a plain break or continue is linear flow: for +1, if +2
        ("def f(xs):\n    for x in xs:\n        if x:\n            break\n        continue\n", 3),
        # operator runs in source order: or, and, or
        ("def f(a, b, c, d):\n    return a or b and c or d\n", 3),
        ("def f(a, b, c):\n    return a and b or c\n", 2),
        ("def f(a, b, c):\n    return a and (b and c)\n", 2),
        # an operand of a boolean sequence is still read: or +1, ternary +1
        ("def f(a, b, c):\n    return a or (b if c else 0)\n", 2),
        # a loop's or a try's `else` is a branch like any other: +1, body nested
        ("def f(xs):\n    for x in xs:\n        pass\n    else:\n        if xs:\n            return 1\n", 4),
        ("def f():\n    try:\n        g()\n    except E:\n        pass\n    else:\n        h()\n    finally:\n        if k():\n            j()\n", 3),
        # nested ternaries: 1 + 2
        ("def f(x, y):\n    return 1 if x else (2 if y else 3)\n", 3),
        # a lambda nests: ternary at nesting 1
        ("def f():\n    return lambda x: 1 if x else 2\n", 2),
        # a decorator factory: neither wrapper level is charged
        ("""
         def deco(arg):
             def decorator(fn):
                 def wrapper(*a):
                     if arg:
                         return None
                     return fn(*a)
                 return wrapper
             return decorator
         """, 1),
        ('def f():\n    """Doc."""\n    def g(x):\n        if x:\n            return 1\n    return g\n', 1),
        # a class starts a new scope: its methods begin at level 0
        ("def f():\n    class C:\n        def m(self, x):\n            if x:\n                return 1\n    return C\n", 1),
        # parentheses the tree can prove: an `or` under an `and` is its own run
        ("def f(a, b, c, d):\n    return a and (b or c) and d\n", 2),
        ("def f(a, b, c):\n    while a or b:\n        assert a and c\n", 3),
        ("async def f(xs, p):\n    async with p:\n        async for x in xs:\n            if x:\n                return x\n", 3),
        ("def f():\n    try:\n        g()\n    except* E:\n        pass\n", 1),
    ],
)
def test_cognitive(source, expected):
    assert cognitive(_fn(source)) == expected


@pytest.mark.parametrize(
    "source, expected",
    [
        ("def f():\n    return 1\n", 0),
        ("def f(xs):\n    for x in xs:\n        if x:\n            with x:\n                return x\n", 3),
        # a chain is one level however long, and so is what hangs off each arm
        ("""
         def f(x):
             if x == 1:
                 return 1
             elif x == 2:
                 return 2
             elif x == 3:
                 for y in x:
                     return y
             else:
                 return 0
         """, 2),
        # an `if` inside `else:` is a real second level
        ("def f(x, y):\n    if x:\n        return 1\n    else:\n        if y:\n            return 2\n", 2),
        ("def f(x):\n    match x:\n        case 1:\n            if x:\n                return 1\n", 2),
        # a closure's structures count toward the function that holds it
        ("def f():\n    def g(xs):\n        for x in xs:\n            if x:\n                return x\n    return g\n", 2),
    ],
)
def test_nesting_depth(source, expected):
    assert nesting_depth(_fn(source)) == expected
