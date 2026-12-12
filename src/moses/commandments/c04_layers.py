"""Commandment 4 — Layers add abstraction.

Flags a DelegationWrapper, reason ``delegation_wrapper``: a class that stores
an injected object (``self.x = param`` in ``__init__``) and forwards public
methods to it by the same name (a body of one ``self.x.<same name>(...)``,
directly or under ``await``) — at least ``min_forwarders`` of them, and at
least ``forward_fraction`` of its public methods. Such a layer adds no
abstraction over the object it wraps. The same-name requirement spares
genuine Adapters and Facades, which transform the interface.

The Span is the whole class, the symbol its name. ``None`` when the Codebase
has no class.
"""

from __future__ import annotations

import ast
from collections import Counter
from dataclasses import dataclass

from ..models import Violation
from ._ast_helpers import is_dunder, is_private, iter_classes, methods_of, walk
from .base import Commandment

NUMBER = 4
NAME = "Layers add abstraction"


@dataclass(frozen=True)
class RuleConfig:
    min_forwarders: int = 3
    forward_fraction: float = 0.6


def _self_name(method) -> str | None:
    args = method.args.args
    return args[0].arg if args else None


def _wrapped_attrs(cls: ast.ClassDef) -> set[str]:
    """self.<attr> names assigned directly from an __init__ parameter."""
    attrs: set[str] = set()
    for m in methods_of(cls):
        if m.name != "__init__":
            continue
        params = {a.arg for a in m.args.args}
        self_name = _self_name(m)
        for node in walk(m):
            if isinstance(node, ast.Assign) and len(node.targets) == 1:
                tgt = node.targets[0]
                if (
                    isinstance(tgt, ast.Attribute)
                    and isinstance(tgt.value, ast.Name)
                    and tgt.value.id == self_name
                    and isinstance(node.value, ast.Name)
                    and node.value.id in params
                ):
                    attrs.add(tgt.attr)
    return attrs


def _forwards_to(method, self_name: str | None) -> str | None:
    """If body is a single `self.<attr>.<same name>(...)`, return <attr>, else None."""
    body = [
        s
        for s in method.body
        if not (isinstance(s, ast.Expr) and isinstance(s.value, ast.Constant) and isinstance(s.value.value, str))
    ]
    if len(body) != 1:
        return None
    stmt = body[0]
    call = stmt.value if isinstance(stmt, (ast.Return, ast.Expr)) else None
    if isinstance(call, ast.Await):
        call = call.value
    if not isinstance(call, ast.Call) or not isinstance(call.func, ast.Attribute):
        return None
    if call.func.attr != method.name:  # same-name forwarding only
        return None
    inner = call.func.value
    if isinstance(inner, ast.Attribute) and isinstance(inner.value, ast.Name) and inner.value.id == self_name:
        return inner.attr
    return None


def _is_delegation_wrapper(cls: ast.ClassDef, config: RuleConfig) -> bool:
    wrapped = _wrapped_attrs(cls)
    if not wrapped:
        return False
    public = [m for m in methods_of(cls) if not is_dunder(m.name) and not is_private(m.name)]
    if not public:
        return False
    fwd: Counter = Counter()
    for m in public:
        attr = _forwards_to(m, _self_name(m))
        if attr in wrapped:
            fwd[attr] += 1
    if not fwd:
        return False
    best = max(fwd.values())
    return best >= config.min_forwarders and best / len(public) >= config.forward_fraction


class Layers(Commandment):
    number = NUMBER
    name = NAME
    RuleConfig = RuleConfig

    def detect(self, codebase, config: RuleConfig) -> list[Violation] | None:
        classes = list(iter_classes(codebase))
        if not classes:
            return None
        return [
            Violation(
                commandment=NUMBER,
                reason="delegation_wrapper",
                file=source.relpath,
                line=cls.lineno,
                end_line=cls.end_lineno or cls.lineno,
                symbol=cls.name,
            )
            for source, cls in classes
            if _is_delegation_wrapper(cls, config)
        ]
