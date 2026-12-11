"""Complexity primitives shared by the Complexity Tablet's Commandments.

``cyclomatic`` follows the SlopCodeBench node list, so the Tablet's
FlaggedShare stays comparable with that benchmark's erosion metric.
"""

from __future__ import annotations

import ast
import math
from typing import Iterator

from ..models import Codebase, SourceFile, FunctionMass
from ._ast_helpers import FunctionNode, parse_file

_DECISIONS = (
    ast.If,
    ast.For,
    ast.AsyncFor,
    ast.While,
    ast.ExceptHandler,
    ast.Assert,
    ast.IfExp,
    ast.match_case,
)


def cyclomatic(node: ast.AST) -> int:
    """McCabe complexity of a function, its closures included."""
    total = 1
    for child in ast.walk(node):
        if isinstance(child, _DECISIONS):
            total += 1
        elif isinstance(child, ast.BoolOp):
            total += len(child.values) - 1
        elif isinstance(child, ast.comprehension):
            total += 1 + len(child.ifs)
    return total


def top_level_defs(tree: ast.Module) -> Iterator[tuple[str, FunctionNode]]:
    """(qualified name, node) for every function and method that is not nested
    inside another function. Closures belong to the function that holds them."""

    def walk(node: ast.AST, prefix: str) -> Iterator[tuple[str, FunctionNode]]:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                yield f"{prefix}{child.name}", child
            elif isinstance(child, ast.ClassDef):
                yield from walk(child, f"{prefix}{child.name}.")
            else:
                yield from walk(child, prefix)

    yield from walk(tree, "")


def sloc(node: ast.AST, source: SourceFile) -> int:
    """Non-blank lines spanned by ``node``."""
    end = getattr(node, "end_lineno", None) or node.lineno
    return sum(1 for line in range(node.lineno, end + 1) if line in source.non_blank_lines)


def function_masses(codebase: Codebase) -> list[FunctionMass]:
    """The Complexity Tablet's population: one FunctionMass per top-level function or
    method, with mass CC·√SLOC."""
    masses = []
    for source in codebase.files:
        tree = parse_file(source)
        if tree is None:
            continue
        for _name, node in top_level_defs(tree):
            mass = cyclomatic(node) * math.sqrt(sloc(node, source))
            masses.append(FunctionMass(file=source.relpath, lines=(node.lineno,), mass=mass))
    return masses
