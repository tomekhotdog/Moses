"""Commandment 3 — No pass-through methods.

Flags a pass-through, reason ``pass_through``: a function whose body
(docstring aside) is a single ``return`` or expression calling a method on
another object (``obj.method(...)``, ``self.other(...)``, optionally under
``await``) with exactly its own parameters as plain positional names, the
receiver aside, and no keywords. A call to a plain function or builtin is not
delegation, and an argument that is computed (a literal, a comprehension, an
expression) means the function does work of its own. The shape is
``_ast_helpers.forwarded_call``, which #30 shares to tell a forwarder.

Forwarding the author did not choose is left alone: a dunder, a function
that calls ``super()``, and a decorated function (a property, a registered
filter).

The Span is the whole function, the symbol its qualified name. ``None`` when
the Codebase has no function.
"""

from __future__ import annotations

import ast
from dataclasses import dataclass

from ..models import Violation
from ._ast_helpers import forwarded_call, is_dunder, iter_functions, walk
from .base import Commandment

NUMBER = 3
NAME = "No pass-through methods"


@dataclass(frozen=True)
class RuleConfig:
    pass


def _is_asked_for(node) -> bool:
    """Forwarding the author did not choose: a dunder, a call up to
    ``super()``, or a function a decorator turns into something else (a
    property, a registered filter). Never flagged."""
    if node.decorator_list or is_dunder(node.name):
        return True
    return any(
        isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "super"
        for n in walk(node)
    )


class PassThrough(Commandment):
    number = NUMBER
    name = NAME
    RuleConfig = RuleConfig

    def detect(self, codebase, config: RuleConfig) -> list[Violation] | None:
        functions = list(iter_functions(codebase))
        if not functions:
            return None
        return [
            Violation(
                commandment=NUMBER,
                reason="pass_through",
                file=f.file.relpath,
                line=f.lineno,
                end_line=f.node.end_lineno or f.lineno,
                symbol=f.qualname or f.name,
            )
            for f in functions
            if forwarded_call(f.node) is not None and not _is_asked_for(f.node)
        ]
