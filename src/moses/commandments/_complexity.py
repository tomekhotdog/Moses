"""Complexity primitives shared by the Complexity Tablet's Commandments.

Complexity is counted on the stdlib ``ast``, per function and never by name.
``cyclomatic`` agrees with radon except that a closure counts toward the
function that holds it and a loop's or ``try``'s ``else`` adds nothing.
"""

from __future__ import annotations

import ast
import math
from collections import Counter, defaultdict
from dataclasses import dataclass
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
    """The Complexity Tablet's population: one FunctionMass per FoldedFunction,
    with mass CC·√SLOC taken over the function and its folded helpers."""
    masses = []
    for source in codebase.files:
        tree = parse_file(source)
        if tree is None:
            continue
        for group in folded_functions(tree):
            lines = sum(sloc(node, source) for node in group.members)
            masses.append(
                FunctionMass(
                    file=source.relpath,
                    lines=tuple(line for node in group.members for line in def_lines(node)),
                    mass=group.cyclomatic * math.sqrt(lines),
                )
            )
    return masses


def _is_elif(node: ast.If) -> bool:
    """``node`` has an ``elif``: a lone If in ``orelse`` at the parent's own
    column. An ``if`` written inside an ``else:`` block sits further right."""
    orelse = node.orelse
    return (
        len(orelse) == 1
        and isinstance(orelse[0], ast.If)
        and orelse[0].col_offset == node.col_offset
    )


def _operator_runs(node: ast.BoolOp) -> tuple[int, list[ast.expr]]:
    """(runs of like operators in source order, the non-boolean operands).
    ``a or b and c or d`` reads as three runs; so does a parenthesised
    ``a and (b and c)``, which is why a nested BoolOp of the same operator
    breaks the run."""
    tokens: list[type | None] = []
    operands: list[ast.expr] = []

    def walk(boolop: ast.BoolOp) -> None:
        for index, value in enumerate(boolop.values):
            if index:
                tokens.append(type(boolop.op))
            if not isinstance(value, ast.BoolOp):
                operands.append(value)
                continue
            parenthesised = type(value.op) is type(boolop.op)
            if parenthesised:
                tokens.append(None)
            walk(value)
            if parenthesised:
                tokens.append(None)

    walk(node)
    runs = sum(
        1
        for index, token in enumerate(tokens)
        if token is not None and (index == 0 or tokens[index - 1] is not token)
    )
    return runs, operands


class _Cognitive(ast.NodeVisitor):
    """Cognitive complexity after the SonarSource specification: +1 per break
    in linear flow, plus the current nesting level for structures that nest."""

    def __init__(self) -> None:
        self.score = 0
        self._nesting = 0

    def _nested(self, nodes) -> None:
        self._nesting += 1
        for node in nodes:
            self.visit(node)
        self._nesting -= 1

    def _else(self, body) -> None:
        if body:
            self.score += 1
            self._nested(body)

    def visit_If(self, node: ast.If, is_elif: bool = False) -> None:
        self.score += 1 if is_elif else 1 + self._nesting
        self.visit(node.test)
        self._nested(node.body)
        if _is_elif(node):
            self.visit_If(node.orelse[0], is_elif=True)
        else:
            self._else(node.orelse)

    def _loop(self, node) -> None:
        self.score += 1 + self._nesting
        for field in ("target", "iter", "test"):
            child = getattr(node, field, None)
            if child is not None:
                self.visit(child)
        self._nested(node.body)
        self._else(node.orelse)

    visit_For = _loop
    visit_AsyncFor = _loop
    visit_While = _loop

    def _try(self, node) -> None:
        # `try` and `finally` are linear flow; each handler is a break.
        for statement in node.body:
            self.visit(statement)
        for handler in node.handlers:
            self.visit(handler)
        self._else(node.orelse)
        for statement in node.finalbody:
            self.visit(statement)

    visit_Try = _try
    visit_TryStar = _try

    def visit_ExceptHandler(self, node: ast.ExceptHandler) -> None:
        self.score += 1 + self._nesting
        if node.type is not None:
            self.visit(node.type)
        self._nested(node.body)

    def visit_Match(self, node: ast.Match) -> None:
        # One flow break however many cases: mutually exclusive arms are a real
        # reduction in load (see docs/lessons.md).
        self.score += 1 + self._nesting
        self.visit(node.subject)
        self._nested(node.cases)

    def visit_IfExp(self, node: ast.IfExp) -> None:
        self.score += 1 + self._nesting
        self._nested([node.test, node.body, node.orelse])

    def visit_BoolOp(self, node: ast.BoolOp) -> None:
        runs, operands = _operator_runs(node)
        self.score += runs
        for operand in operands:
            self.visit(operand)

    def _closure(self, node) -> None:
        self._nesting += 1
        self.generic_visit(node)
        self._nesting -= 1

    visit_FunctionDef = _closure
    visit_AsyncFunctionDef = _closure
    visit_Lambda = _closure


def _is_wrapper(function: FunctionNode) -> bool:
    """The decorator idiom: nothing but nested functions and ``return name``.
    Its inner function is the real body, so it is not charged for nesting."""
    body = list(function.body)
    if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant):
        body = body[1:]  # docstring
    if len(body) < 2 or not isinstance(body[-1], ast.Return):
        return False
    return isinstance(body[-1].value, ast.Name) and all(
        isinstance(statement, (ast.FunctionDef, ast.AsyncFunctionDef)) for statement in body[:-1]
    )


def cognitive(function: FunctionNode) -> int:
    """Cognitive complexity of a function's body, its closures included.

    Follows SonarSource's increments, with two departures: recursion is not
    charged (it needs a call graph), and a ``match`` is one break however many
    cases, which is how the specification treats ``switch``.
    """
    visitor = _Cognitive()
    for statement in function.body:
        if _is_wrapper(function) and not isinstance(statement, ast.Return):
            visitor.generic_visit(statement)
        else:
            visitor.visit(statement)
    return visitor.score


_NESTS = (
    ast.If,
    ast.For,
    ast.AsyncFor,
    ast.While,
    ast.Try,
    ast.TryStar,
    ast.With,
    ast.AsyncWith,
    ast.Match,
)


def nesting_depth(function: FunctionNode) -> int:
    """Deepest nesting of control structures in a function, its closures
    included. An ``if``/``elif`` chain is one level, as it is on the page."""

    def below(node: ast.AST, depth: int) -> int:
        """The deepest level among ``node``'s descendants, ``node`` at ``depth``."""
        elif_arm = node.orelse[0] if isinstance(node, ast.If) and _is_elif(node) else None
        best = depth
        for child in ast.iter_child_nodes(node):
            if child is not elif_arm and isinstance(child, _NESTS):
                best = max(best, below(child, depth + 1))
            else:
                best = max(best, below(child, depth))
        return best

    return below(function, 0)


@dataclass(frozen=True)
class FoldedFunction:
    """A function together with the single-use private helpers folded into it.
    ``members`` starts with the function itself."""

    qualname: str
    root: FunctionNode
    members: tuple[FunctionNode, ...]
    cognitive: int
    cyclomatic: int


def _is_private(name: str) -> bool:
    return name.startswith("_") and not (name.startswith("__") and name.endswith("__"))


def _reference(node: ast.AST, owner: str, defs: dict) -> tuple[str, str] | None:
    """The definition ``node`` refers to, if any: a bare name for a module-level
    function, ``self.x`` or ``cls.x`` for a method of the class ``owner``."""
    if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
        key = ("", node.id)
    elif (
        isinstance(node, ast.Attribute)
        and isinstance(node.value, ast.Name)
        and node.value.id in ("self", "cls")
    ):
        key = (owner, node.attr)
    else:
        return None
    return key if key in defs else None


def _walk_outside(node: ast.AST, skip: set[int]) -> Iterator[ast.AST]:
    for child in ast.iter_child_nodes(node):
        if id(child) in skip:
            continue
        yield child
        yield from _walk_outside(child, skip)


def _standalone(qualname: str, node: FunctionNode) -> FoldedFunction:
    return FoldedFunction(qualname, node, (node,), cognitive(node), cyclomatic(node))


def folded_functions(tree: ast.Module) -> list[FoldedFunction]:
    """Group each top-level function with the private helpers that only it
    references. Splitting a function into single-use helpers leaves its group's
    complexity, and its mass, where they were."""
    named = [(name.rpartition(".")[::2], name, node) for name, node in top_level_defs(tree)]
    defs = {key: node for key, _name, node in named}  # a redefinition wins
    references: Counter = Counter()
    calls: dict = defaultdict(Counter)
    for key, node in defs.items():
        for sub in ast.walk(node):
            target = _reference(sub, key[0], defs)
            if target is not None and target != key:
                references[target] += 1
                calls[key][target] += 1
    for sub in _walk_outside(tree, {id(node) for node in defs.values()}):
        target = _reference(sub, "", defs)
        if target is not None:
            references[target] += 1

    def helpers_of(key) -> list:
        return [h for h in calls[key] if _is_private(h[1]) and references[h] == 1]

    folded = {h for key in defs for h in helpers_of(key)}

    def members_of(key, seen: set) -> list:
        keys = [key]
        for helper in helpers_of(key):
            if helper not in seen:
                seen.add(helper)
                keys.extend(members_of(helper, seen))
        return keys

    groups = []
    for key, name, node in named:
        if defs[key] is not node:
            groups.append(_standalone(name, node))  # shadowed by a redefinition
            continue
        if key in folded:
            continue
        nodes = tuple(defs[k] for k in members_of(key, {key}))
        groups.append(
            FoldedFunction(
                qualname=name,
                root=node,
                members=nodes,
                cognitive=sum(cognitive(n) for n in nodes),
                cyclomatic=sum(cyclomatic(n) for n in nodes) - (len(nodes) - 1),
            )
        )
    # Private helpers that only reference each other belong to no caller.
    covered = {id(n) for g in groups for n in g.members}
    groups.extend(_standalone(name, node) for _key, name, node in named if id(node) not in covered)
    return groups
