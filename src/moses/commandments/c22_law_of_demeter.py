"""Commandment 22 — Law of Demeter.

Metric: mean intermediate-attribute depth at call sites rooted on a Name.
Skip module imports, pathlib idioms, and fluent builders
(with_/set_/add_/build/configure/copy/clone). Curve: 100 − 50·max(0, M − 1).

Score v3 (``detect``) flags the call instead of averaging: ``deep_chain`` for
a call with two or more attributes between its root and the method called
(``order.customer.wallet.charge()``), which is what ``evaluate`` lists. The
Span is the call's own lines, the symbol the function around it, the detail
``depth`` and ``chain``. Left alone, as in ``evaluate``: chains rooted on an
imported name, chains through a fluent name, and chains broken by a call
(``a.b().c()``). Also left alone: a chain rooted on a class the file defines
(``Colour.RED.value.upper()``), which names a thing and does not reach
through one. Also left alone: a chain that ends in a method of a plain
value, a ``dict``, ``str``, ``bytes`` or ``list`` (``get``, ``items``,
``append``, ``decode``, ``strip``…: ``self._r.headers.get("Host")``,
``request.url.query.decode("ascii")``). It reads a value two attributes
away and asks the value for something; 18 of 35 sampled hits were such
tails. ``None`` when the Codebase has no call.

The types are not known here: a class of the Codebase with a method named
``get`` or ``update`` is let off too.
"""

from __future__ import annotations

import ast
from dataclasses import dataclass

from ..models import CommandmentResult, Violation
from ._ast_helpers import clamp, mean, parse_file, walk_with_symbol
from .base import Commandment

NUMBER = 22
NAME = "Law of Demeter"


@dataclass(frozen=True)
class RuleConfig:
    budget: float = 1.0
    slope: float = 50.0

_FLUENT_PREFIXES = ("with_", "set_", "add_")
_FLUENT_NAMES = {"build", "configure", "copy", "clone"}


def _is_fluent(attr: str) -> bool:
    return attr.startswith(_FLUENT_PREFIXES) or attr in _FLUENT_NAMES


def _chain_depth(call: ast.Call, imports: set[str]) -> int | None:
    """Count intermediate attribute hops for a call rooted on a Name.

    e.g. a.b.c.d() -> attribute chain b,c,d; the call target is the last attr,
    intermediates are b,c -> depth 2. Returns None if not Name-rooted or skipped.
    """
    func = call.func
    if not isinstance(func, ast.Attribute):
        return None
    attrs: list[str] = []
    node: ast.AST = func
    while isinstance(node, ast.Attribute):
        attrs.append(node.attr)
        node = node.value
    if not isinstance(node, ast.Name):
        return None
    root = node.id
    if root in imports:
        return None
    # attrs is reversed: [final_call_attr, ..., first_attr]
    # intermediate hops = number of attribute accesses before the final call
    intermediates = attrs[1:]  # drop the called method itself
    if not intermediates:
        return 0
    if any(_is_fluent(a) for a in attrs):
        return None
    if root in ("self", "cls"):
        # one hop on self is fine; deeper chains still count.
        intermediates = attrs[1:]
    return len(intermediates)


def _collect_imports(tree: ast.Module) -> set[str]:
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                names.add((alias.asname or alias.name).split(".")[0])
        elif isinstance(node, ast.ImportFrom):
            for alias in node.names:
                names.add(alias.asname or alias.name)
    return names


VIOLATION_DEPTH = 2  # intermediate attributes at which ``evaluate`` lists a call

# Methods of plain values (dict, str, bytes, list): a chain ending in one asks
# a value for something, it does not reach into an object's behaviour.
_VALUE_METHODS = frozenset({
    "get", "setdefault", "pop", "items", "keys", "values", "update", "extend", "append",
    "insert", "remove", "copy", "encode", "decode", "split", "rsplit", "join", "strip",
    "lstrip", "rstrip", "lower", "upper", "title", "startswith", "endswith", "replace",
    "format",
})


def _chain_text(call: ast.Call) -> str:
    """``a.b.c.d`` for the call ``a.b.c.d(...)``."""
    parts: list[str] = []
    node: ast.AST = call.func
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    parts.append(node.id)  # ``_chain_depth`` has checked the root is a Name
    return ".".join(reversed(parts))


class LawOfDemeter(Commandment):
    number = NUMBER
    name = NAME
    RuleConfig = RuleConfig

    def evaluate(self, codebase, config: RuleConfig) -> CommandmentResult:
        depths = []
        violations = []
        for source in codebase.files:
            tree = parse_file(source)
            if tree is None:
                continue
            imports = _collect_imports(tree)
            for node in ast.walk(tree):
                if isinstance(node, ast.Call):
                    depth = _chain_depth(node, imports)
                    if depth is None:
                        continue
                    depths.append(depth)
                    if depth >= 2:
                        violations.append(
                            {
                                "file": source.relpath,
                                "line": getattr(node, "lineno", 0),
                                "function": "<call>",
                                "depth": depth,
                            }
                        )

        if not depths:
            return self.not_measured()

        m = mean(depths)
        score = clamp(100 - config.slope * max(0, m - config.budget))
        violations.sort(key=lambda v: v["depth"], reverse=True)

        return CommandmentResult(
            number=NUMBER,
            name=NAME,
            metric=round(m, 2),
            score_contribution=score,
            status="measured",
            detail={"mean_chain_depth": round(m, 2), "call_sites": len(depths)},
            violations=violations[:50],
        )

    def detect(self, codebase, config: RuleConfig) -> list[Violation] | None:
        found = []
        measured = False
        for source in codebase.files:
            tree = parse_file(source)
            if tree is None:
                continue
            # A chain rooted on a module, or on a class this file defines,
            # walks a namespace: nothing was handed over to reach through.
            namespaces = _collect_imports(tree) | {
                node.name for node in ast.walk(tree) if isinstance(node, ast.ClassDef)
            }
            for symbol, node in walk_with_symbol(tree):
                if not isinstance(node, ast.Call):
                    continue
                measured = True
                if isinstance(node.func, ast.Attribute) and node.func.attr in _VALUE_METHODS:
                    continue
                depth = _chain_depth(node, namespaces)
                if depth is not None and depth >= VIOLATION_DEPTH:
                    found.append(
                        Violation(
                            commandment=NUMBER,
                            reason="deep_chain",
                            file=source.relpath,
                            line=node.lineno,
                            end_line=node.end_lineno or node.lineno,
                            symbol=symbol,
                            detail={"depth": depth, "chain": _chain_text(node)},
                        )
                    )
        found.sort(key=lambda v: (v.file, v.line, v.detail["chain"]))
        return found if measured else None
