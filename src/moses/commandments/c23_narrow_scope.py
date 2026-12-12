"""Commandment 23 — Narrow variable scope.

Flags ``long_lived_local`` for a variable bound in a function's body (not a
parameter, not declared ``global`` or ``nonlocal``) whose live range is over
``gap_budget`` statements: the statements that begin after its first
binding, up to its last use. A use in a closure or a comprehension is a use
(so is a closure's ``nonlocal`` write); a nested scope that binds the name
has its own. The Span is the statement of the first binding (its own lines
and its column), the symbol the function, the detail ``name`` and ``live_range``.

The plan also asked for the gap before the first read (``measure =
"first_read"``, detail ``gap``), and for the definition that orders more
Corpus pairs correctly to be kept. At a budget of 10 statements the live
range orders 23 of the 24 pairs right and 1 wrong; the first read 19 right,
4 tied, 1 wrong. The first read stays available for comparison. ``None``
when no function binds a local.
"""

from __future__ import annotations

import ast
from bisect import bisect_right
from dataclasses import dataclass

from ..models import Violation
from ._ast_helpers import (
    FunctionInfo,
    binding_statements,
    iter_functions,
    own_lines,
    own_nodes,
    scope_names,
    statement_lines,
)
from .base import Commandment

NUMBER = 23
NAME = "Narrow variable scope"


@dataclass(frozen=True)
class RuleConfig:
    # A local is flagged when its live range (or, with
    # measure="first_read", the gap before its first read) is over this many
    # statements.
    gap_budget: int = 10
    measure: str = "live_range"  # or "first_read": first binding to first read


class NarrowScope(Commandment):
    number = NUMBER
    name = NAME
    RuleConfig = RuleConfig

    def detect(self, codebase, config: RuleConfig) -> list[Violation] | None:
        found = []
        judged = False
        for f in iter_functions(codebase):
            locals_found, flagged = _far_locals(f, config)
            judged = judged or locals_found
            found.extend(flagged)
        return sorted(found, key=lambda v: (v.file, v.line, v.detail["name"])) if judged else None


def _far_locals(f: FunctionInfo, config: RuleConfig) -> tuple[bool, list[Violation]]:
    """Whether ``f`` binds a local, and a Violation for each local of ``f``
    that is declared far from its use."""
    args = f.node.args
    parameters = {
        arg.arg
        for arg in (*args.posonlyargs, *args.args, *args.kwonlyargs, args.vararg, args.kwarg)
        if arg is not None
    }
    declared = {
        name
        for node in own_nodes(f.node)
        if isinstance(node, (ast.Global, ast.Nonlocal))
        for name in node.names
    }
    by_name: dict[str, list[ast.Name]] = {}
    for node in scope_names(f.node):
        if node.id not in parameters and node.id not in declared:
            by_name.setdefault(node.id, []).append(node)
    starts = [first for first, _last in statement_lines(f.file)]

    def statements_between(first: int, last: int) -> int:
        return bisect_right(starts, last) - bisect_right(starts, first)

    found = []
    bound_any = False
    for name, nodes in by_name.items():
        nodes.sort(key=lambda node: (node.lineno, node.col_offset))
        binding = next((node for node in nodes if isinstance(node.ctx, ast.Store)), None)
        if binding is None:
            continue  # read only: a global or a builtin
        bound_any = True
        after = nodes[nodes.index(binding) + 1 :]
        if config.measure == "live_range":
            key, size = "live_range", statements_between(binding.lineno, max(node.lineno for node in nodes))
        else:
            read = next((node for node in after if isinstance(node.ctx, ast.Load)), None)
            if read is None:
                continue
            key, size = "gap", statements_between(binding.lineno, read.lineno)
        if size > config.gap_budget:
            statement = binding_statements(f.file)[id(binding)]
            line, end_line = own_lines(statement)
            found.append(
                Violation(
                    commandment=NUMBER,
                    reason="long_lived_local",
                    file=f.file.relpath,
                    line=line,
                    end_line=end_line,
                    symbol=f.qualname or f.name,
                    detail={"name": name, key: size},
                    column=statement.col_offset,
                )
            )
    return bound_any, found
