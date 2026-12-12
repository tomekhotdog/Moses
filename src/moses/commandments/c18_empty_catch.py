"""Commandment 18 — No empty catch blocks.

Flags an ``except`` handler that makes the failure disappear. The reason
says how, checked in this order:

- ``empty_handler``: the body is only ``pass`` or ``...``;
- ``only_logs``: every statement is a log call (``print(…)`` or a method
  named ``debug``, ``info``, ``warning``, ``warn``, ``error``,
  ``exception``, ``critical`` or ``log``);
- ``returns_default``: apart from log calls, the body only returns a value a
  caller cannot tell from a real result: a string, a number (``-1``
  included) or an empty container. ``None`` and a bool are answers ("not
  there", "no") and are not flagged;
- ``broad_no_reraise``: a bare ``except:`` or one catching ``Exception`` or
  ``BaseException`` that neither re-raises, ends the program (``sys.exit``,
  ``os._exit``, ``exit``, ``quit``), nor hands the exception on to anything
  other than a log call.

The Span is the handler, from its ``except`` line to the end of its body;
the symbol is the function or class around it. ``None`` when no file
parses.
"""

from __future__ import annotations

import ast
from dataclasses import dataclass

from ..models import Violation
from ._ast_helpers import own_nodes, parse_file, walk, walk_with_symbol
from .base import Commandment

NUMBER = 18
NAME = "No empty catch blocks"


@dataclass(frozen=True)
class RuleConfig:
    pass


def _is_empty_handler(handler: ast.ExceptHandler) -> bool:
    body = handler.body
    if len(body) != 1:
        return False
    stmt = body[0]
    if isinstance(stmt, ast.Pass):
        return True
    if isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Constant):
        return stmt.value.value is Ellipsis
    return False


_LOG_METHODS = frozenset(
    {"debug", "info", "warning", "warn", "error", "exception", "critical", "log"}
)
_BROAD = frozenset({"Exception", "BaseException"})


def _is_log_call(statement: ast.stmt) -> bool:
    if not (isinstance(statement, ast.Expr) and isinstance(statement.value, ast.Call)):
        return False
    func = statement.value.func
    if isinstance(func, ast.Name):
        return func.id == "print"
    return isinstance(func, ast.Attribute) and func.attr in _LOG_METHODS


def _is_stand_in(value: ast.expr | None) -> bool:
    """A value the caller cannot tell from a real result: a string, a number,
    an empty container. ``None`` and a bool are answers ("not there", "no")."""
    if isinstance(value, ast.UnaryOp):
        value = value.operand  # -1
    if isinstance(value, ast.Constant):
        return isinstance(value.value, (str, bytes, int, float, complex)) and not isinstance(
            value.value, bool
        )
    if isinstance(value, ast.Dict):
        return not value.keys
    return isinstance(value, (ast.List, ast.Tuple, ast.Set)) and not value.elts


def _is_broad(handler: ast.ExceptHandler) -> bool:
    caught = handler.type
    if caught is None:
        return True
    names = caught.elts if isinstance(caught, ast.Tuple) else [caught]
    return any(isinstance(name, ast.Name) and name.id in _BROAD for name in names)


def _is_exit(node: ast.AST) -> bool:
    """``sys.exit(…)``, ``os._exit(…)``, ``exit(…)``: the failure ends the program."""
    func = node.func if isinstance(node, ast.Call) else None
    if isinstance(func, ast.Attribute):
        return func.attr in ("exit", "_exit")
    return isinstance(func, ast.Name) and func.id in ("exit", "quit")


def _deals_with_it(handler: ast.ExceptHandler) -> bool:
    """The handler re-raises, ends the program, or hands the exception on to
    something other than a log."""
    nodes = list(own_nodes(handler))
    if any(isinstance(node, ast.Raise) or _is_exit(node) for node in nodes):
        return True
    logged = {
        id(inner)
        for statement in handler.body
        if _is_log_call(statement)
        for inner in walk(statement)
    }
    return any(
        isinstance(node, ast.Name) and node.id == handler.name and id(node) not in logged
        for node in nodes
    )


def _swallows(handler: ast.ExceptHandler) -> str | None:
    """How ``handler`` makes the failure disappear, or ``None`` if it does not."""
    if _is_empty_handler(handler):
        return "empty_handler"
    body = handler.body
    if all(_is_log_call(s) for s in body):
        return "only_logs"
    rest = [s for s in body if not _is_log_call(s)]
    if all(isinstance(s, ast.Return) and _is_stand_in(s.value) for s in rest):
        return "returns_default"
    if _is_broad(handler) and not _deals_with_it(handler):
        return "broad_no_reraise"
    return None


class NoEmptyCatch(Commandment):
    number = NUMBER
    name = NAME
    RuleConfig = RuleConfig

    def detect(self, codebase, config: RuleConfig) -> list[Violation] | None:
        found: list[Violation] = []
        measured = False
        for source in codebase.files:
            tree = parse_file(source)
            if tree is None:
                continue
            measured = True
            for symbol, node in walk_with_symbol(tree):
                reason = _swallows(node) if isinstance(node, ast.ExceptHandler) else None
                if reason:
                    found.append(
                        Violation(
                            commandment=NUMBER,
                            reason=reason,
                            file=source.relpath,
                            line=node.lineno,
                            end_line=node.end_lineno or node.lineno,
                            symbol=symbol,
                        )
                    )
        return sorted(found, key=lambda v: (v.file, v.line)) if measured else None
