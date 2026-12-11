"""Clone detection over normalised syntax trees.

A Clone is a run of sibling statements inside a function whose shape occurs
somewhere else in the Codebase. Shape is the syntax tree with what a
copy-and-adapt edit changes taken out: the names of variables and parameters,
string and number literals, annotations, docstrings, and the names of nested
definitions. A literal inside a list, tuple, set or dict adds nothing to a
run's size, so a table of data is never large enough to be a Clone. What is kept is what makes two pieces of code do the same thing:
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
import hashlib
from collections import defaultdict
from dataclasses import dataclass

from ..models import Codebase
from ._ast_helpers import is_string_statement, iter_functions

_UNCOUNTED = (ast.operator, ast.unaryop, ast.boolop, ast.cmpop, ast.expr_context)
_DEFS = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
# Fields that a copy-and-adapt edit changes, or that say nothing about behaviour.
_DROPPED = frozenset({"ctx", "annotation", "returns", "type_comment", "type_params", "kind"})
_KEPT_CONSTANTS = (type(None), bool, type(Ellipsis))
_CONTAINERS = (ast.List, ast.Tuple, ast.Set, ast.Dict)
# Nodes whose `name` (or `rest`) is a variable the code binds.
_BINDERS = (*_DEFS, ast.ExceptHandler, ast.MatchAs, ast.MatchStar, ast.MatchMapping)


@dataclass(frozen=True)
class Clone:
    file: str
    line: int
    end_line: int
    symbol: str
    nodes: int  # size of its largest run
    # "file:line" of another copy: outside this one when there is such a copy,
    # else the repeat inside it (the same block three times in a row).
    also_at: str


@dataclass(frozen=True)
class _Run:
    file: str
    line: int
    end_line: int
    symbol: str
    nodes: int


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
        if field in _DROPPED or (field in ("name", "rest") and isinstance(node, _BINDERS)):
            continue
        if field == "arg" and isinstance(node, ast.arg):
            continue
        value = getattr(node, field, None)
        children = value if isinstance(value, list) else [value]
        for child in children:
            if isinstance(child, ast.AST):
                if isinstance(child, ast.stmt) and is_string_statement(child):
                    continue
                is_callee = field == "func" and isinstance(node, ast.Call)
                weight = _shape(child, parts, callee=is_callee)
                if not (isinstance(node, _CONTAINERS) and isinstance(child, ast.Constant)):
                    size += weight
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
            is_elif = field == "orelse" and len(block) == 1 and isinstance(block[0], ast.If)
            if block and isinstance(block[0], ast.stmt) and not is_elif:
                # (an elif is part of the if above it, not a block of its own)
                lists.append([s for s in block if not is_string_statement(s)])
            pending.extend(child for child in block if not isinstance(child, _DEFS))
    return lists


def _runs(function, min_nodes: int) -> list[tuple[tuple[bytes, ...], _Run]]:
    """(shape, run) for the shortest run from each statement that reaches
    ``min_nodes``. A shape is a digest per statement, the same in every run
    of the program whatever the hash seed."""
    found = []
    for statements in _statement_lists(function.node):
        shapes, sizes = [], []
        for statement in statements:
            parts: list[str] = []
            sizes.append(_shape(statement, parts))
            shapes.append(hashlib.blake2b("".join(parts).encode(), digest_size=16).digest())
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
            found.append((tuple(window), run))
    return found


def _apart(a: _Run, b: _Run) -> bool:
    return a.file != b.file or a.end_line < b.line or b.end_line < a.line


def _merged(runs: list[tuple[_Run, list[_Run]]]) -> list[Clone]:
    """Overlapping runs of one file become one Clone."""
    groups: list[tuple[_Run, int, int, list[_Run]]] = []  # first run, end, nodes, copies
    for run, copies in sorted(runs, key=lambda pair: (pair[0].file, pair[0].line, pair[0].end_line)):
        if groups and groups[-1][0].file == run.file and run.line <= groups[-1][1]:
            first, end, nodes, known = groups[-1]
            groups[-1] = (first, max(end, run.end_line), max(nodes, run.nodes), known + copies)
        else:
            groups.append((run, run.end_line, run.nodes, list(copies)))
    clones = []
    for first, end, nodes, copies in groups:
        outside = [c for c in copies if c.file != first.file or c.end_line < first.line or c.line > end]
        other = min(outside or copies, key=lambda c: (c.file, c.line))
        clones.append(
            Clone(first.file, first.line, end, first.symbol, nodes, f"{other.file}:{other.line}")
        )
    return clones


def find_clones(codebase: Codebase, min_nodes: int) -> list[Clone]:
    """Every Clone in ``codebase``, in (file, line) order."""
    min_nodes = max(min_nodes, 1)
    by_shape: dict[tuple[bytes, ...], list[_Run]] = defaultdict(list)
    for function in iter_functions(codebase):
        try:
            runs = _runs(function, min_nodes)
        except RecursionError:
            continue  # an expression too deep to walk; nothing to compare
        for shape, run in runs:
            by_shape[shape].append(run)
    cloned: list[tuple[_Run, list[_Run]]] = []
    for group in by_shape.values():
        if len(group) < 2:
            continue
        # Runs of one shape that overlap each other are one copy seen twice.
        # The first and the last of the group are nearly always enough to tell.
        ends = (group[0], group[-1])
        for run in group:
            copies = [other for other in ends if other is not run and _apart(run, other)]
            if not copies:  # rare: look through the whole group
                copies = [other for other in group if other is not run and _apart(run, other)][:1]
            if copies:
                cloned.append((run, copies))
    return _merged(cloned)
