"""Commandment 32 — Defensive noise.

Code that guards against what it has no reason to expect. Three patterns:

- ``try_heavy``: a function with ``try_budget`` or more ``try`` statements of
  its own that catch something (a ``try``/``finally`` cleans up and does not
  count); the Span is the function, the detail ``tries``.
- ``chained_get``: ``d.get(k, {}).get(…)`` (or ``dict()`` as the default), a
  lookup that cannot fail and cannot say which key was missing; the Span is
  the chain, one Violation for the outermost link.
- ``isinstance_ladder``: an ``if``/``elif`` chain with ``ladder_budget`` or
  more arms testing ``isinstance`` (also under ``not``, ``and``, ``or``);
  the Span is the whole chain, its other arms included, the detail ``arms``.

The symbol is the function or class around the finding. ``None`` when no
file parses.
"""

from __future__ import annotations

import ast
from dataclasses import dataclass

from ..models import Violation
from ._ast_helpers import iter_functions, own_nodes, parse_file, walk_with_symbol
from .base import Commandment

NUMBER = 32
NAME = "Defensive noise"

_TRIES = (ast.Try, ast.TryStar)


@dataclass(frozen=True)
class RuleConfig:
    try_budget: int = 3  # ``try`` statements at which a function is flagged
    ladder_budget: int = 3  # ``isinstance`` arms at which a chain is flagged


def _is_get(node: ast.AST) -> bool:
    return (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "get"
    )


def _is_empty_dict(node: ast.expr) -> bool:
    if isinstance(node, ast.Dict):
        return not node.keys
    return (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "dict"
        and not node.args
        and not node.keywords
    )


def _is_chained_get(node: ast.AST) -> bool:
    """``<x>.get(k, {}).get(…)``: a ``get`` on a ``get`` that defaults to an
    empty dict."""
    if not _is_get(node):
        return False
    inner = node.func.value
    return _is_get(inner) and len(inner.args) == 2 and _is_empty_dict(inner.args[1])


def _tests_isinstance(test: ast.expr) -> bool:
    if isinstance(test, ast.UnaryOp):
        return _tests_isinstance(test.operand)
    if isinstance(test, ast.BoolOp):
        return any(_tests_isinstance(value) for value in test.values)
    return (
        isinstance(test, ast.Call)
        and isinstance(test.func, ast.Name)
        and test.func.id == "isinstance"
    )


def _arms(chain: ast.If) -> list[ast.If]:
    """The ``if`` and every ``elif`` under it."""
    arms = [chain]
    while len(arms[-1].orelse) == 1 and isinstance(arms[-1].orelse[0], ast.If):
        arms.append(arms[-1].orelse[0])
    return arms


def _patterns(tree: ast.Module, relpath: str, config: RuleConfig) -> list[Violation]:
    nodes = list(walk_with_symbol(tree))
    # An inner link of a chain, or an ``elif``, belongs to the Violation above it.
    inner = {id(node.func.value) for _, node in nodes if _is_chained_get(node)}
    inner |= {id(arm) for _, node in nodes if isinstance(node, ast.If) for arm in _arms(node)[1:]}
    found = []
    for symbol, node in nodes:
        if id(node) in inner:
            continue
        detail: dict = {}
        if _is_chained_get(node):
            reason = "chained_get"
        elif isinstance(node, ast.If):
            arms = sum(_tests_isinstance(arm.test) for arm in _arms(node))
            if arms < config.ladder_budget:
                continue
            reason, detail = "isinstance_ladder", {"arms": arms}
        else:
            continue
        found.append(
            Violation(
                commandment=NUMBER,
                reason=reason,
                file=relpath,
                line=node.lineno,
                end_line=node.end_lineno or node.lineno,
                symbol=symbol,
                detail=detail,
            )
        )
    return found


class DefensiveNoise(Commandment):
    number = NUMBER
    name = NAME
    RuleConfig = RuleConfig

    def detect(self, codebase, config: RuleConfig) -> list[Violation] | None:
        trees = [(source, parse_file(source)) for source in codebase.files]
        if not any(tree is not None for _, tree in trees):
            return None
        found = [
            violation
            for source, tree in trees
            if tree is not None
            for violation in _patterns(tree, source.relpath, config)
        ]
        for f in iter_functions(codebase):
            # try/finally cleans up; only a try that catches is defending.
            tries = sum(isinstance(n, _TRIES) and bool(n.handlers) for n in own_nodes(f.node))
            if tries >= config.try_budget:
                found.append(
                    Violation(
                        commandment=NUMBER,
                        reason="try_heavy",
                        file=f.file.relpath,
                        line=f.lineno,
                        end_line=f.node.end_lineno or f.lineno,
                        symbol=f.qualname or f.name,
                        detail={"tries": tries},
                    )
                )
        return sorted(found, key=lambda v: (v.file, v.line, v.reason))
