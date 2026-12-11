"""Commandment 33 — Dead code.

Code that cannot run or is never used: a reader still has to understand it,
and a maintainer still has to keep it compiling. Three patterns:

- ``unreachable``: statements after a ``return``, ``raise``, ``continue`` or
  ``break`` in the same block; the Span is those statements. A lone ``yield``
  there is the idiom that makes a stub a generator, and is left alone.
- ``unused_private``: a module-level function or class with a private name
  that nothing in the Codebase refers to; the Span is the definition.
- ``unused_parameter``: a parameter that the body of a module-level function
  never reads, when the Codebase calls that function and never hands it on as
  a value; the Span is the parameter.

What is left alone, because the signature is not the author's to choose:
methods, nested and decorated functions, stubs, dunders, ``*args`` and
``**kwargs``, parameters named with a leading underscore, functions used as
callbacks (handed on as a value), and functions the Codebase itself never
calls (their callers are elsewhere). A private name reached only through a
computed ``getattr`` is reported as unused.

Minted for Score v3: it has Violations and no v2 score.
"""

from __future__ import annotations

import ast
from collections import Counter
from dataclasses import dataclass

from ..models import Violation
from ._ast_helpers import is_docstring, is_dunder, is_private, parse_file, walk_with_symbol
from .base import Commandment

NUMBER = 33
NAME = "Dead code"

_EXITS = (ast.Return, ast.Raise, ast.Continue, ast.Break)
_BLOCKS = ("body", "orelse", "finalbody")
_DEFS = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
_FRAME_READERS = frozenset({"locals", "vars"})


@dataclass(frozen=True)
class RuleConfig:
    pass


def _only_yields(statement: ast.stmt) -> bool:
    """``yield`` after ``raise`` is how a stub is made a generator."""
    return isinstance(statement, ast.Expr) and isinstance(statement.value, (ast.Yield, ast.YieldFrom))


def _unreachable(tree: ast.Module) -> list[tuple[str, int, int]]:
    """(symbol, first line, last line) of each run of statements after an exit."""
    found = []
    for symbol, node in [("", tree), *walk_with_symbol(tree)]:
        for field in _BLOCKS:
            block = getattr(node, field, None)
            if not isinstance(block, list) or not block or not isinstance(block[0], ast.stmt):
                continue
            exit_at = next((i for i, s in enumerate(block) if isinstance(s, _EXITS)), None)
            after = block[exit_at + 1 :] if exit_at is not None else []
            if after and not all(_only_yields(s) for s in after):
                found.append((symbol, after[0].lineno, after[-1].end_lineno or after[-1].lineno))
    return found


def _references(tree: ast.Module) -> Counter:
    """How often each name is referred to: read, reached as an attribute, or
    imported from this module's siblings."""
    counts: Counter = Counter()
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
            counts[node.id] += 1
        elif isinstance(node, ast.Attribute):
            counts[node.attr] += 1
        elif isinstance(node, ast.ImportFrom):
            counts.update(alias.name for alias in node.names)
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            if node.value.isidentifier():
                counts[node.value] += 1  # __all__, getattr(module, "name")
    return counts


def _unused_private(tree: ast.Module, everywhere: Counter) -> list[ast.AST]:
    found = []
    for node in tree.body:
        if not isinstance(node, _DEFS) or node.decorator_list:
            continue
        if not is_private(node.name) or is_dunder(node.name):
            continue
        if everywhere[node.name] == _references(node)[node.name]:
            found.append(node)  # every reference is its own (recursion)
    return found


def _is_stub(function: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    """A body that does nothing yet: ``pass``, ``...``, a docstring, a bare
    ``raise`` of something."""
    body = [s for s in function.body if not is_docstring(s)]
    return all(
        isinstance(s, (ast.Pass, ast.Raise))
        or (isinstance(s, ast.Expr) and isinstance(s.value, ast.Constant))
        for s in body
    )


@dataclass(frozen=True)
class _Uses:
    """How the Codebase uses its names: called directly, or handed on."""

    called: Counter
    handed_on: Counter

    @classmethod
    def of(cls, trees: list[ast.Module]) -> "_Uses":
        called: Counter = Counter()
        handed_on: Counter = Counter()
        for tree in trees:
            callees = {id(node.func) for node in ast.walk(tree) if isinstance(node, ast.Call)}
            for node in ast.walk(tree):
                if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
                    name = node.id
                elif isinstance(node, ast.Attribute):
                    name = node.attr
                else:
                    continue
                (called if id(node) in callees else handed_on)[name] += 1
        return cls(called, handed_on)

    def owns_its_signature(self, name: str) -> bool:
        """Called here and never passed around: nobody else dictates what
        parameters it takes."""
        return self.called[name] > 0 and self.handed_on[name] == 0


def _unused_parameters(tree: ast.Module, uses: _Uses) -> list[tuple[str, ast.arg]]:
    found = []
    for node in tree.body:
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        if node.decorator_list or is_dunder(node.name) or _is_stub(node):
            continue
        if not uses.owns_its_signature(node.name):
            continue
        read = {n.id for n in ast.walk(node) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load)}
        if read & _FRAME_READERS:
            continue  # locals() reads every parameter
        parameters = [*node.args.posonlyargs, *node.args.args, *node.args.kwonlyargs]
        found.extend(
            (node.name, parameter)
            for parameter in parameters
            if parameter.arg not in read and not parameter.arg.startswith("_")
        )
    return found


class DeadCode(Commandment):
    number = NUMBER
    name = NAME
    RuleConfig = RuleConfig

    def detect(self, codebase, config: RuleConfig) -> list[Violation] | None:
        trees = [(source, tree) for source in codebase.files if (tree := parse_file(source))]
        if not trees:
            return None
        everywhere: Counter = Counter()
        for _source, tree in trees:
            everywhere.update(_references(tree))
        uses = _Uses.of([tree for _source, tree in trees])
        found = []

        def flag(reason, relpath, symbol, line, end_line, **detail):
            found.append(
                Violation(
                    commandment=NUMBER, reason=reason, file=relpath, line=line,
                    end_line=end_line, symbol=symbol, detail=detail,
                )
            )

        for source, tree in trees:
            for symbol, first, last in _unreachable(tree):
                flag("unreachable", source.relpath, symbol, first, last)
            for node in _unused_private(tree, everywhere):
                flag("unused_private", source.relpath, node.name, node.lineno,
                     node.end_lineno or node.lineno)
            for function, parameter in _unused_parameters(tree, uses):
                flag("unused_parameter", source.relpath, function, parameter.lineno,
                     parameter.end_lineno or parameter.lineno, parameter=parameter.arg)
        return sorted(found, key=lambda v: (v.file, v.line, v.reason))
