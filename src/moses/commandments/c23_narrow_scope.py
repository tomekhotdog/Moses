"""Commandment 23 — Narrow variable scope.

Per local var: (last_use_line − first_assign_line) / function_LOC. Mean.
Curve: 100 − 200·max(0, M − 0.3).

Score v3 (``detect``) flags the local instead of averaging:
``declared_far_from_use`` for a variable bound in a function's body (not a
parameter, not declared ``global`` or ``nonlocal``) whose live range is over
``gap_budget`` statements: the statements that begin after its first
binding, up to its last use. A use in a closure or a comprehension is a use
(so is a closure's ``nonlocal`` write); a nested scope that binds the name
has its own. The Span is the statement of the first binding (its line and
column), the symbol the function, the detail ``name`` and ``live_range``.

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

from ..models import CommandmentResult, Violation
from ._ast_helpers import (
    FunctionInfo,
    binding_statements,
    clamp,
    iter_functions,
    mean,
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
    scope_budget: float = 0.3
    slope: float = 200.0
    # Score v3: a local is flagged when its live range (or, with
    # measure="first_read", the gap before its first read) is over this many
    # statements.
    gap_budget: int = 10
    measure: str = "live_range"  # or "first_read": first binding to first read


def _local_live_ranges(node) -> dict[str, tuple[int, int]]:
    """For each assigned local, (first_assign_line, last_use_line)."""
    first_assign: dict[str, int] = {}
    last_use: dict[str, int] = {}

    for child in ast.walk(node):
        if isinstance(child, ast.Name):
            line = getattr(child, "lineno", None)
            if line is None:
                continue
            if isinstance(child.ctx, ast.Store):
                if child.id not in first_assign:
                    first_assign[child.id] = line
                last_use[child.id] = max(last_use.get(child.id, line), line)
            elif isinstance(child.ctx, ast.Load):
                if child.id in first_assign:
                    last_use[child.id] = max(last_use.get(child.id, line), line)

    return {
        name: (first_assign[name], last_use.get(name, first_assign[name]))
        for name in first_assign
    }


class NarrowScope(Commandment):
    number = NUMBER
    name = NAME
    RuleConfig = RuleConfig

    def evaluate(self, codebase, config: RuleConfig) -> CommandmentResult:
        ratios = []
        violations = []
        for f in iter_functions(codebase):
            func_loc = max(1, f.non_blank_loc)
            ranges = _local_live_ranges(f.node)
            for var, (first, last) in ranges.items():
                ratio = (last - first) / func_loc
                ratios.append(ratio)
                if ratio > 0.5:
                    violations.append(
                        {
                            "file": f.file.relpath,
                            "line": first,
                            "function": f.qualname or f.name,
                            "variable": var,
                            "scope_ratio": round(ratio, 2),
                        }
                    )

        if not ratios:
            return self.not_measured()

        m = mean(ratios)
        score = clamp(100 - config.slope * max(0, m - config.scope_budget))
        violations.sort(key=lambda v: v["scope_ratio"], reverse=True)

        return CommandmentResult(
            number=NUMBER,
            name=NAME,
            metric=round(m, 3),
            score_contribution=score,
            status="measured",
            detail={"mean_scope_ratio": round(m, 3), "local_count": len(ratios)},
            violations=violations[:50],
        )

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
                    reason="declared_far_from_use",
                    file=f.file.relpath,
                    line=line,
                    end_line=end_line,
                    symbol=f.qualname or f.name,
                    detail={"name": name, key: size},
                    column=statement.col_offset,
                )
            )
    return bound_any, found
