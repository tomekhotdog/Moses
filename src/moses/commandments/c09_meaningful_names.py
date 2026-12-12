"""Commandment 9 — Meaningful names.

Two deterministic signals over non-test files, each spanning the statement
that binds the name (its own lines and its column):

- ``cryptic_name``: a one-letter local (except ``_``) whose live range,
  counted in statements (those that begin after its first binding, up to its
  last use), is over ``live_range_budget``. Tight loop indices stay clean;
  an ``x`` that threads through a whole function does not. Counting
  statements, not lines, keeps a reformat from turning a name cryptic. A
  nested function's or a comprehension's own variables are its own (two
  one-line comprehensions reusing ``a`` do not merge into one wide range); a
  closure or a comprehension reading the outer name uses it. The Span is the
  statement of the first binding, the symbol the function, the detail
  ``name`` and ``live_range``.
- ``short_public_name``: a module-level public function or class (not
  private, not a dunder) whose name is shorter than ``min_public_name_len``
  — 2-character public API names carry no meaning. The Span is the ``def``
  or ``class`` statement, the symbol and detail ``name`` the name.

``None`` when no non-test file has a function or class: nothing nameable.

Known miss (accepted): renaming ``x`` to ``xx`` clears ``cryptic_name``
without improving anything — deterministic analysis cannot judge what a name
means.
"""

from __future__ import annotations

import ast
from bisect import bisect_right
from dataclasses import dataclass

from ..models import Violation
from ._ast_helpers import (
    FunctionInfo,
    binding_statements,
    def_span,
    is_dunder,
    is_private,
    iter_functions,
    own_lines,
    parse_file,
    scope_names,
    statement_lines,
    walk,
)
from .base import Commandment

NUMBER = 9
NAME = "Meaningful names"


@dataclass(frozen=True)
class RuleConfig:
    # Budget from the 80-repository Benchmark (2026-12-11): statement-weighted
    # 80th percentile of the pooled units, 6 statements (p70 4, p90 11).
    live_range_budget: int = 6
    min_public_name_len: int = 3


class MeaningfulNames(Commandment):
    number = NUMBER
    name = NAME
    RuleConfig = RuleConfig

    def detect(self, codebase, config: RuleConfig) -> list[Violation] | None:
        files = [f for f in codebase.files if not f.is_test]
        found = []
        nameable = False
        for source in files:
            tree = parse_file(source)
            if tree is None:
                continue
            nameable = nameable or any(isinstance(node, _DEFINITIONS) for node in walk(tree))
            for node in tree.body:
                if not isinstance(node, _DEFINITIONS) or is_private(node.name) or is_dunder(node.name):
                    continue
                if len(node.name) < config.min_public_name_len:
                    line, end_line = def_span(node)
                    found.append(
                        Violation(
                            commandment=NUMBER,
                            reason="short_public_name",
                            file=source.relpath,
                            line=line,
                            end_line=end_line,
                            symbol=node.name,
                            detail={"name": node.name},
                            column=node.col_offset,
                        )
                    )
        if not nameable:
            return None
        for f in iter_functions(codebase):
            if not f.file.is_test:
                found.extend(_cryptic_names(f, config.live_range_budget))
        return sorted(found, key=lambda v: (v.file, v.line, v.symbol))


_DEFINITIONS = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)


def _cryptic_names(f: FunctionInfo, budget: int) -> list[Violation]:
    """A Violation for each one-letter local of ``f`` whose live range runs
    over ``budget`` statements."""
    names = [node for node in scope_names(f.node) if len(node.id) == 1 and node.id != "_"]
    bindings: dict[str, ast.Name] = {}
    for node in names:
        if isinstance(node.ctx, ast.Store):
            first = bindings.get(node.id)
            if first is None or (node.lineno, node.col_offset) < (first.lineno, first.col_offset):
                bindings[node.id] = node
    starts = [first for first, _last in statement_lines(f.file)]
    statements = binding_statements(f.file)
    found = []
    for name, binding in bindings.items():
        last_use = max(node.lineno for node in names if node.id == name)
        live_range = bisect_right(starts, last_use) - bisect_right(starts, binding.lineno)
        if live_range > budget:
            statement = statements[id(binding)]
            line, end_line = own_lines(statement)
            found.append(
                Violation(
                    commandment=NUMBER,
                    reason="cryptic_name",
                    file=f.file.relpath,
                    line=line,
                    end_line=end_line,
                    symbol=f.qualname or f.name,
                    detail={"name": name, "live_range": live_range},
                    column=statement.col_offset,
                )
            )
    return found
