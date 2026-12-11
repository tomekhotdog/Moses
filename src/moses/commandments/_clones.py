"""Clone detection over normalised syntax trees.

A Clone is a run of sibling statements inside a function whose shape occurs
somewhere else in the Codebase. Shape is the syntax tree with what a
copy-and-adapt edit changes taken out: the names of variables and parameters,
string and number literals, annotations, docstrings, and the names of nested
definitions. What is kept is what makes two pieces of code do the same thing:
structure, operators, attribute names, the names of called functions and
keyword arguments.

From each statement the shortest run reaching ``min_nodes`` is hashed, so a
long duplicated block is found as a chain of overlapping runs, which are merged
into one Clone per copy. Two limits, both on purpose: code at module or class
level is declarations and wiring and is not searched, and a run that repeats one
simple statement shape (``parser.add_argument(…)`` ten times) is not a Clone.
"""

from __future__ import annotations

import ast
from collections import defaultdict
from dataclasses import dataclass

from ..models import Codebase
from ._ast_helpers import iter_functions

_UNCOUNTED = (ast.operator, ast.unaryop, ast.boolop, ast.cmpop, ast.expr_context)
_DEFS = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
# Fields that a copy-and-adapt edit changes, or that say nothing about behaviour.
_DROPPED = frozenset({"ctx", "annotation", "returns", "type_comment", "type_params", "kind"})
_KEPT_CONSTANTS = (type(None), bool, type(Ellipsis))


@dataclass(frozen=True)
class Clone:
    file: str
    line: int
    end_line: int
    symbol: str
    nodes: int
    also_at: str  # "file:line" of another copy


@dataclass(frozen=True)
class _Run:
    file: str
    line: int
    end_line: int
    symbol: str
    nodes: int


def _is_docstring(statement: ast.stmt) -> bool:
    return (
        isinstance(statement, ast.Expr)
        and isinstance(statement.value, ast.Constant)
        and isinstance(statement.value.value, str)
    )


def _shape(node: ast.AST, parts: list[str], callee: bool = False) -> int:
    """Append the normalised form of ``node`` to ``parts``; return its size."""
    if isinstance(node, _UNCOUNTED):
        parts.append(type(node).__name__)
        return 0
    if isinstance(node, ast.Name):
        parts.append(f"Name:{node.id}" if callee else "Name")
        return 1
    if isinstance(node, ast.Constant):
        kept = isinstance(node.value, _KEPT_CONSTANTS)
        parts.append(repr(node.value) if kept else "Const")
        return 1
    size = 1
    parts.append(type(node).__name__ + "(")
    for field in node._fields:
        if field in _DROPPED or (field == "name" and isinstance(node, (*_DEFS, ast.ExceptHandler))):
            continue
        if field == "arg" and isinstance(node, ast.arg):
            continue
        value = getattr(node, field, None)
        children = value if isinstance(value, list) else [value]
        for child in children:
            if isinstance(child, ast.AST):
                if isinstance(child, ast.stmt) and _is_docstring(child):
                    continue
                is_callee = field == "func" and isinstance(node, ast.Call)
                size += _shape(child, parts, callee=is_callee)
            elif child is not None:
                parts.append(repr(child))
        parts.append(";")
    parts.append(")")
    return size


def _statement_lists(function: ast.AST) -> list[list[ast.stmt]]:
    """Every list of sibling statements that belongs to ``function`` itself:
    its body and the bodies of its compound statements, not those of
    definitions nested in it."""
    lists: list[list[ast.stmt]] = []
    pending: list[ast.AST] = [function]
    while pending:
        node = pending.pop()
        for field in ("body", "orelse", "finalbody", "handlers", "cases"):
            block = getattr(node, field, None)
            if not isinstance(block, list):
                continue
            if block and isinstance(block[0], ast.stmt):
                lists.append([s for s in block if not _is_docstring(s)])
            pending.extend(child for child in block if not isinstance(child, _DEFS))
    return lists


def _runs(function, min_nodes: int) -> list[tuple[int, _Run]]:
    """(hash, run) for the shortest run from each statement that reaches
    ``min_nodes``."""
    found = []
    for statements in _statement_lists(function.node):
        shapes, sizes = [], []
        for statement in statements:
            parts: list[str] = []
            sizes.append(_shape(statement, parts))
            shapes.append(hash("".join(parts)))
        for first in range(len(statements)):
            size, last = 0, first
            while last < len(statements) and size < min_nodes:
                size += sizes[last]
                last += 1
            if size < min_nodes:
                break  # no later statement of this list can reach it either
            window = shapes[first:last]
            simple = not hasattr(statements[first], "body")
            if len(window) > 1 and len(set(window)) == 1 and simple:
                continue  # one simple statement, repeated
            run = _Run(
                file=function.file.relpath,
                line=statements[first].lineno,
                end_line=statements[last - 1].end_lineno or statements[last - 1].lineno,
                symbol=function.qualname or function.name,
                nodes=size,
            )
            found.append((hash(tuple(window)), run))
    return found


def _apart(a: _Run, b: _Run) -> bool:
    return a.file != b.file or a.end_line < b.line or b.end_line < a.line


def _merged(runs: list[tuple[_Run, _Run]]) -> list[Clone]:
    """Overlapping runs of one file become one Clone."""
    clones: list[Clone] = []
    for run, other in sorted(runs, key=lambda pair: (pair[0].file, pair[0].line, pair[0].end_line)):
        last = clones[-1] if clones else None
        if last and last.file == run.file and run.line <= last.end_line:
            clones[-1] = Clone(
                file=last.file,
                line=last.line,
                end_line=max(last.end_line, run.end_line),
                symbol=last.symbol,
                nodes=max(last.nodes, run.nodes),
                also_at=last.also_at,
            )
        else:
            clones.append(
                Clone(run.file, run.line, run.end_line, run.symbol, run.nodes,
                      also_at=f"{other.file}:{other.line}")
            )
    return clones


def find_clones(codebase: Codebase, min_nodes: int) -> list[Clone]:
    """Every Clone in ``codebase``, in (file, line) order."""
    by_hash: dict[int, list[_Run]] = defaultdict(list)
    for function in iter_functions(codebase):
        try:
            runs = _runs(function, min_nodes)
        except RecursionError:
            continue  # an expression too deep to walk; nothing to compare
        for key, run in runs:
            by_hash[key].append(run)
    cloned: list[tuple[_Run, _Run]] = []
    for group in by_hash.values():
        if len(group) < 2:
            continue
        for run in group:
            other = next((o for o in group if o is not run and _apart(run, o)), None)
            if other is not None:
                cloned.append((run, other))
    return _merged(cloned)
