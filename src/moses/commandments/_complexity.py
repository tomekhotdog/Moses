"""Complexity primitives shared by the Complexity Tablet's Commandments.

Everything is counted on the stdlib ``ast``, per function and never by name:

- ``cyclomatic`` agrees with radon except that a closure counts toward the
  function that holds it and a loop's or ``try``'s ``else`` adds nothing;
- ``cognitive`` follows the SonarSource specification (departures are listed
  on the function);
- ``nesting_depth`` is the deepest nesting of control structures;
- ``statements`` is a function's size, and ``function_masses`` the Tablet's
  population: one FunctionMass each, CC·√statements;
- ``folded_functions`` groups a function with the private helpers used only
  on its behalf, so that splitting it up does not make it look simpler.
"""

from __future__ import annotations

import ast
import math
from collections import defaultdict
from dataclasses import dataclass
from typing import Iterator

from ..models import Codebase, FunctionMass
from ._ast_helpers import FunctionNode, parse_file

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


def _is_docstring(statement: ast.stmt) -> bool:
    return (
        isinstance(statement, ast.Expr)
        and isinstance(statement.value, ast.Constant)
        and isinstance(statement.value.value, str)
    )


def statements(function: FunctionNode) -> int:
    """The size of a function in statements: its ``def`` and every statement
    under it, closures included, docstrings aside. Unlike a count of lines it
    does not move when the code is re-wrapped or its comments change."""
    docstrings = {
        id(node.body[0])
        for node in ast.walk(function)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
        and _is_docstring(node.body[0])
    }
    return sum(
        1
        for node in ast.walk(function)
        if isinstance(node, ast.stmt) and id(node) not in docstrings
    )


def function_masses(codebase: Codebase) -> list[FunctionMass]:
    """The Complexity Tablet's population: one FunctionMass per top-level
    function or method, with mass CC·√statements."""
    masses = []
    for source in codebase.files:
        tree = parse_file(source)
        if tree is None:
            continue
        for _name, node in top_level_defs(tree):
            mass = cyclomatic(node) * math.sqrt(statements(node))
            masses.append(FunctionMass(file=source.relpath, lines=def_lines(node), mass=mass))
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


def _read_operators(boolop: ast.BoolOp, tokens: list[type], operands: list[ast.expr]) -> int:
    """Append ``boolop``'s operators to ``tokens`` in source order and collect
    its non-boolean operands. Returns the runs found in parenthesised operands,
    which are read on their own."""
    aside = 0
    for index, value in enumerate(boolop.values):
        if index:
            tokens.append(type(boolop.op))
        if not isinstance(value, ast.BoolOp):
            operands.append(value)
        elif isinstance(boolop.op, ast.Or) and isinstance(value.op, ast.And):
            # `a or b and c`: precedence alone nests it, so it reads in line.
            aside += _read_operators(value, tokens, operands)
        else:
            # Same operator, or an `or` under an `and`: only parentheses do that.
            aside += _operator_runs(value, operands)
    return aside


def _operator_runs(boolop: ast.BoolOp, operands: list[ast.expr]) -> int:
    """Runs of like boolean operators, in source order: ``a or b and c or d``
    reads as three. The syntax tree cannot tell ``x or (a and b) or y`` from the
    same without parentheses, so that also reads as three."""
    tokens: list[type] = []
    aside = _read_operators(boolop, tokens, operands)
    changes = sum(1 for before, after in zip(tokens, tokens[1:]) if before is not after)
    runs = changes + 1 if tokens else 0
    return aside + runs


_DEFS = (ast.FunctionDef, ast.AsyncFunctionDef)


def _is_wrapper(function: FunctionNode) -> bool:
    """The decorator idiom: nothing but nested functions and ``return name``.
    The inner function is the real body, so it is not charged for nesting."""
    body = list(function.body)
    if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant):
        body = body[1:]  # docstring
    return any(isinstance(statement, _DEFS) for statement in body) and all(
        isinstance(statement, _DEFS)
        or (isinstance(statement, ast.Return) and isinstance(statement.value, ast.Name))
        for statement in body
    )


class _Cognitive(ast.NodeVisitor):
    """Cognitive complexity after the SonarSource specification: +1 per break
    in linear flow, plus the current nesting level for structures that nest."""

    def __init__(self) -> None:
        self.score = 0
        self._nesting = 0
        self._unnested: set[int] = set()  # functions that do not raise the level

    def enter(self, function: FunctionNode) -> None:
        """Score the body of ``function`` at the current level."""
        if _is_wrapper(function):
            self._unnested.update(id(s) for s in function.body if isinstance(s, _DEFS))
        for statement in function.body:
            self.visit(statement)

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
        operands: list[ast.expr] = []
        self.score += _operator_runs(node, operands)
        for operand in operands:
            self.visit(operand)

    def _closure(self, node: FunctionNode) -> None:
        raised = 0 if id(node) in self._unnested else 1
        self._nesting += raised
        for expression in (*node.decorator_list, node.args):
            self.visit(expression)
        self.enter(node)
        self._nesting -= raised

    visit_FunctionDef = _closure
    visit_AsyncFunctionDef = _closure

    def visit_Lambda(self, node: ast.Lambda) -> None:
        self._nested([node.args, node.body])

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        # A class starts a new scope to read: its methods begin at level 0.
        self._unnested.update(id(s) for s in node.body if isinstance(s, _DEFS))
        outer, self._nesting = self._nesting, 0
        self.generic_visit(node)
        self._nesting = outer


def cognitive(function: FunctionNode) -> int:
    """Cognitive complexity of a function's body, its closures included.

    Follows SonarSource's increments. Known departures: recursion is not
    charged (it needs a call graph); a ``match`` is one break however many
    cases, as the specification treats ``switch``; a lambda nests, as the
    specification says, though SonarSource's Python analyser does not; the
    function's own decorators and defaults are not part of its body.
    """
    visitor = _Cognitive()
    visitor.enter(function)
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
    """A function judged together with the private helpers that only it uses.
    ``members`` holds (qualified name, node) pairs, the function itself first."""

    qualname: str
    members: tuple[tuple[str, FunctionNode], ...]
    cognitive: int
    cyclomatic: int


_Key = tuple[str, str]  # (owning class or "", name)


def _is_private(name: str) -> bool:
    return name.startswith("_") and not (name.startswith("__") and name.endswith("__"))


def _reference(node: ast.AST, owner: str, defs: dict[_Key, FunctionNode]) -> _Key | None:
    """The definition ``node`` refers to, if any: a bare name for a module-level
    function; ``self.x`` or ``cls.x`` for a method of the class ``owner``;
    ``Name.x`` for a method of the class ``Name``."""
    if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
        key = ("", node.id)
    elif isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
        base = node.value.id
        key = (owner, node.attr) if owner and base in ("self", "cls") else (base, node.attr)
    else:
        return None
    return key if key in defs else None


_Named = list[tuple[_Key, str, FunctionNode]]


def _users(tree: ast.Module, named: _Named, defs: dict[_Key, FunctionNode]) -> dict[_Key, set]:
    """Who refers to each definition: the functions whose bodies name it, and
    ``None`` for any reference outside a function body (module or class level,
    a decorator, a default)."""
    users: dict[_Key, set[_Key | None]] = {key: set() for key in defs}
    in_a_body: set[int] = set()
    for key, _name, function in named:
        for statement in function.body:
            for node in ast.walk(statement):
                in_a_body.add(id(node))
                target = _reference(node, key[0], defs)
                if target is not None and target != key:
                    users[target].add(key)
    for node in ast.walk(tree):
        if id(node) not in in_a_body:
            target = _reference(node, "", defs)
            if target is not None:
                users[target].add(None)
    return users


def _entries(defs: dict[_Key, FunctionNode], users: dict[_Key, set]) -> set[_Key]:
    """The functions a reader can arrive at from outside: public ones, ones
    referenced outside any function body, and private ones nothing here uses
    (another module, or a base class, may). Every function is reachable from
    one: of private functions that only use each other, the first is an entry."""
    uses: dict[_Key, list[_Key]] = defaultdict(list)
    for target, by in users.items():
        for user in by - {None}:
            uses[user].append(target)
    reached: set[_Key] = set()

    def reach(key: _Key) -> None:
        pending = [key]
        while pending:
            current = pending.pop()
            if current not in reached:
                reached.add(current)
                pending.extend(uses[current])

    entries = {
        key for key in defs if not _is_private(key[1]) or None in users[key] or not users[key]
    }
    for key in entries:
        reach(key)
    for key in defs:  # in source order
        if key not in reached:
            entries.add(key)
            reach(key)
    return entries


def _hosts(defs: dict[_Key, FunctionNode], users: dict[_Key, set]) -> dict[_Key, _Key]:
    """The function each helper folds into: the nearest one that every use of
    the helper passes through (its immediate dominator among the module's
    references, counted from the entries)."""
    entries = _entries(defs, users)
    everything = set(defs)
    through = {key: {key} if key in entries else everything for key in defs}
    changed = True
    while changed:
        changed = False
        for key in defs:
            if key in entries:
                continue
            shared = set.intersection(*(through[user] for user in users[key]))
            if through[key] != shared | {key}:
                through[key] = shared | {key}
                changed = True
    return {
        key: max(passed - {key}, key=lambda other: len(through[other]))
        for key, passed in through.items()
        if len(passed) > 1
    }


def folded_functions(tree: ast.Module) -> list[FoldedFunction]:
    """Group each function with the private helpers used only on its behalf,
    however often and however indirectly. Splitting a function into such
    helpers leaves its complexity where it was."""
    named = [(name.rpartition(".")[::2], name, node) for name, node in top_level_defs(tree)]
    defs = {key: node for key, _name, node in named}  # a redefinition wins
    hosts = _hosts(defs, _users(tree, named, defs))

    def root_of(key: _Key) -> _Key:
        while key in hosts:
            key = hosts[key]
        return key

    groups: dict[int, list[tuple[str, FunctionNode]]] = defaultdict(list)
    for key, name, node in named:
        shadowed = defs[key] is not node
        root = node if shadowed else defs[root_of(key)]
        groups[id(root)].append((name, node))

    folded = []
    for _key, name, node in named:
        if id(node) not in groups:
            continue  # a helper, listed under the function it folds into
        helpers = [pair for pair in groups[id(node)] if pair[1] is not node]
        nodes = [node, *(helper for _name, helper in helpers)]
        folded.append(
            FoldedFunction(
                qualname=name,
                members=((name, node), *helpers),
                cognitive=sum(cognitive(member) for member in nodes),
                cyclomatic=sum(cyclomatic(member) for member in nodes) - (len(nodes) - 1),
            )
        )
    return folded
