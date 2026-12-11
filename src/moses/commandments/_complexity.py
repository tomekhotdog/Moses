"""Complexity primitives shared by the Complexity Tablet's Commandments.

Complexity is counted on the stdlib ``ast``, per function and never by name.
``cyclomatic`` agrees with radon except that a closure counts toward the
function that holds it and a loop's or ``try``'s ``else`` adds nothing.
"""

from __future__ import annotations

import ast
import math
from typing import Iterator

from ..models import Codebase, FunctionMass
from ._ast_helpers import FunctionNode, parse_file, sloc

_DECISIONS = (
    ast.If,
    ast.For,
    ast.AsyncFor,
    ast.While,
    ast.ExceptHandler,
    ast.Assert,
    ast.IfExp,
)


def _is_default_arm(case: ast.match_case) -> bool:
    """``case _:`` — the path taken when nothing matched, like an ``else``."""
    pattern = case.pattern
    return case.guard is None and isinstance(pattern, ast.MatchAs) and pattern.pattern is None


def _decisions(node: ast.AST) -> int:
    if isinstance(node, _DECISIONS):
        return 1
    if isinstance(node, ast.match_case):
        return 0 if _is_default_arm(node) else 1
    if isinstance(node, ast.BoolOp):
        return len(node.values) - 1
    if isinstance(node, ast.comprehension):
        return 1 + len(node.ifs)
    return 0


def cyclomatic(function: FunctionNode) -> int:
    """McCabe complexity of a function's body, its closures included. The
    signature (decorators, defaults) is not part of the body."""
    return 1 + sum(_decisions(node) for statement in function.body for node in ast.walk(statement))


def top_level_defs(tree: ast.Module) -> Iterator[tuple[str, FunctionNode]]:
    """(qualified name, node) for every function and method that is not nested
    inside another function. Closures belong to the function that holds them.

    Unlike ``iter_functions`` this needs only a tree, and never yields closures.
    """

    def walk(node: ast.AST, prefix: str) -> Iterator[tuple[str, FunctionNode]]:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                yield f"{prefix}{child.name}", child
            elif isinstance(child, ast.ClassDef):
                yield from walk(child, f"{prefix}{child.name}.")
            else:
                yield from walk(child, prefix)

    yield from walk(tree, "")


def def_lines(function: FunctionNode) -> tuple[int, ...]:
    """The ``def`` line of a function and of every closure inside it, so a
    Violation whose Span is a closure flags the function that holds it."""
    return tuple(
        node.lineno
        for node in ast.walk(function)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    )


def function_masses(codebase: Codebase) -> list[FunctionMass]:
    """The Complexity Tablet's population: one FunctionMass per top-level
    function or method, with mass CC·√SLOC."""
    masses = []
    for source in codebase.files:
        tree = parse_file(source)
        if tree is None:
            continue
        for _name, node in top_level_defs(tree):
            mass = cyclomatic(node) * math.sqrt(sloc(node, source))
            masses.append(FunctionMass(file=source.relpath, lines=def_lines(node), mass=mass))
    return masses
