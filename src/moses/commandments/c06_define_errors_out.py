"""Commandment 6 — Define errors out of existence.

Judges each function on its own statements (not those of a function nested
in it), with two reasons:

- ``mixed_none_return``: some ``return`` gives a value and another gives
  ``None`` (a bare ``return`` included), so every caller must check. Left
  alone: a generator, whose bare ``return`` only ends the stream; a function
  whose return annotation admits ``None`` (``None``, ``X | None``,
  ``Optional[X]``, ``Union[X, None]``, also as a string); and a ``return
  None`` directly under ``if <parameter> is None:``, which hands a missing
  argument back rather than failing.
- ``wide_raise_surface``: the function raises ``raise_budget`` or more
  distinct exception types itself (detail ``raises``). Re-raising a name the
  function bound (``raise error`` from an ``except ... as error``) passes on a
  failure that happened elsewhere and is not a new kind.

The Span is the whole function, the symbol its qualified name. ``None`` when
the Codebase has no function.
"""

from __future__ import annotations

import ast
from dataclasses import dataclass

from ..models import Violation
from ._ast_helpers import iter_functions, own_nodes
from .base import Commandment

NUMBER = 6
NAME = "Define errors out of existence"


@dataclass(frozen=True)
class RuleConfig:
    # Distinct exception types at which a function's callers have too much to handle.
    raise_budget: int = 3


# The helpers below judge each function on its own statements.


def _own_raised_types(nodes: list[ast.AST]) -> set[str]:
    """The kinds of exception the function raises itself. Raising a name the
    function bound (``raise error``, ``raise last``) passes on a failure that
    happened elsewhere; it is not a new kind."""
    bound = {node.name for node in nodes if isinstance(node, ast.ExceptHandler)}
    bound |= {n.id for n in nodes if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)}
    types: set[str] = set()
    for node in nodes:
        exc = node.exc if isinstance(node, ast.Raise) else None
        if isinstance(exc, ast.Call):
            exc = exc.func
        if isinstance(exc, ast.Name) and exc.id not in bound:
            types.add(exc.id)
        elif isinstance(exc, ast.Attribute):
            types.add(exc.attr)
    return types


def _is_none(value: ast.expr | None) -> bool:
    return value is None or (isinstance(value, ast.Constant) and value.value is None)


def _passed_through(function: ast.FunctionDef | ast.AsyncFunctionDef, nodes) -> set[int]:
    """ids of the ``return None`` statements directly under ``if <parameter>
    is None:`` — the function hands a missing argument back, it does not fail."""
    args = function.args
    parameters = {a.arg for a in (*args.posonlyargs, *args.args, *args.kwonlyargs)}
    passed: set[int] = set()
    for node in nodes:
        test = node.test if isinstance(node, ast.If) else None
        if (
            isinstance(test, ast.Compare)
            and isinstance(test.left, ast.Name)
            and test.left.id in parameters
            and len(test.ops) == 1
            and isinstance(test.ops[0], ast.Is)
            and _is_none(test.comparators[0])
        ):
            passed.update(id(s) for s in node.body if isinstance(s, ast.Return))
    return passed


def _mixes_none_and_values(function, nodes: list[ast.AST]) -> bool:
    """Some ``return`` gives a value and another gives None. A generator's bare
    ``return`` only ends the stream."""
    if any(isinstance(node, (ast.Yield, ast.YieldFrom)) for node in nodes):
        return False
    returns = [node for node in nodes if isinstance(node, ast.Return)]
    passed = _passed_through(function, nodes)
    nones = [r for r in returns if _is_none(r.value) and id(r) not in passed]
    return bool(nones) and any(not _is_none(r.value) for r in returns)


def _allows_none(annotation: ast.expr | None) -> bool:
    """The annotation says None can come back: ``None``, ``X | None``,
    ``Optional[X]``, ``Union[X, None]``, also when written as a string."""
    if annotation is None:
        return False
    if isinstance(annotation, ast.Constant):
        if isinstance(annotation.value, str):
            try:
                return _allows_none(ast.parse(annotation.value, mode="eval").body)
            except SyntaxError:
                return False
        return annotation.value is None
    if isinstance(annotation, ast.BinOp) and isinstance(annotation.op, ast.BitOr):
        return _allows_none(annotation.left) or _allows_none(annotation.right)
    if isinstance(annotation, ast.Subscript):
        generic = annotation.value
        name = generic.attr if isinstance(generic, ast.Attribute) else getattr(generic, "id", "")
        if name == "Optional":
            return True
        if name == "Union":
            members = annotation.slice
            return any(_allows_none(m) for m in getattr(members, "elts", [members]))
    return False


class DefineErrorsOut(Commandment):
    number = NUMBER
    name = NAME
    RuleConfig = RuleConfig

    def detect(self, codebase, config: RuleConfig) -> list[Violation] | None:
        functions = list(iter_functions(codebase))
        if not functions:
            return None
        found = []
        for f in functions:
            nodes = list(own_nodes(f.node))
            raised = _own_raised_types(nodes)
            reasons: list[tuple[str, dict]] = []
            if _mixes_none_and_values(f.node, nodes) and not _allows_none(f.node.returns):
                reasons.append(("mixed_none_return", {}))
            if len(raised) >= config.raise_budget:
                reasons.append(("wide_raise_surface", {"raises": sorted(raised)}))
            found.extend(
                Violation(
                    commandment=NUMBER,
                    reason=reason,
                    file=f.file.relpath,
                    line=f.lineno,
                    end_line=f.node.end_lineno or f.lineno,
                    symbol=f.qualname or f.name,
                    detail=detail,
                )
                for reason, detail in reasons
            )
        return sorted(found, key=lambda v: (v.file, v.line))
