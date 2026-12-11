"""Commandment 9 — Meaningful names.

Two deterministic signals over non-test files, each tagging its violations
with a reason:

- ``cryptic_name``: a single-character local (except ``_``) whose live range
  (first Store line to last Store/Load line) exceeds ``live_range_budget``
  lines. Tight loop indices stay clean; ``x`` that threads through a whole
  function does not. Names inside comprehensions are excluded entirely —
  comprehension targets have their own scope in Python 3, so two one-line
  comprehensions reusing ``a`` must not merge into one wide range. The
  live-range walk is a self-contained copy of the shape used by C23 — the
  rules measure different things (C23 scores mean scope ratio; this flags
  cryptic names in wide scopes).
- ``short_public_name``: a module-level public def/class whose name is shorter
  than ``min_public_name_len`` — 2-character public API names carry no meaning.

Metric: violations per kLOC (non-blank, non-test).
Curve: 100 - slope * violations_per_kloc.
not_measured when there are no non-test files or they contain nothing
nameable (no functions and no classes).

Gaming note (accepted residual, pinned in test_adversarial_gaming.py): renaming
`x` to `xx` clears cryptic_name without improving anything — deterministic
analysis cannot judge name *meaning*; the LLM Judge is the backstop.

Score v3 (``detect``) flags the same two shapes, each spanning the statement
that binds the name:

- ``cryptic_name``: a one-letter local whose live range, counted in
  statements (those that begin after its first binding, up to its last use),
  is over ``live_range_budget``. Counting statements, not lines, keeps a
  reformat from turning a name cryptic. A nested function's own locals are
  its own; a closure reading the outer name is a use of it. Symbol: the
  function. Detail: ``name``, ``live_range``.
- ``short_public_name``: as above; the Span is the ``def`` or ``class``
  statement, the symbol and detail ``name`` the name.

``None`` as for ``evaluate``: no non-test file, or nothing nameable.
"""

from __future__ import annotations

import ast
from bisect import bisect_right
from dataclasses import dataclass

from ..models import CommandmentResult, Violation
from ._ast_helpers import (
    FunctionInfo,
    clamp,
    def_span,
    is_dunder,
    is_private,
    iter_functions,
    own_nodes,
    parse_file,
    statement_lines,
)
from .base import Commandment

NUMBER = 9
NAME = "Meaningful names"


@dataclass(frozen=True)
class RuleConfig:
    live_range_budget: int = 10
    min_public_name_len: int = 3
    slope: float = 8.0


_COMPREHENSIONS = (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)


def _comprehension_name_ids(node) -> set[int]:
    """Node ids of every Name inside a comprehension — its own scope in Py3."""
    ids: set[int] = set()
    for child in ast.walk(node):
        if isinstance(child, _COMPREHENSIONS):
            ids.update(id(n) for n in ast.walk(child) if isinstance(n, ast.Name))
    return ids


def _single_char_live_ranges(node) -> dict[str, tuple[int, int]]:
    """For each single-character assigned local (except ``_``),
    (first_store_line, last_use_line). Names inside comprehensions are
    skipped: their targets are scoped to the comprehension, not the function."""
    skip = _comprehension_name_ids(node)
    first_store: dict[str, int] = {}
    last_use: dict[str, int] = {}

    for child in ast.walk(node):
        if isinstance(child, ast.Name) and id(child) not in skip:
            name = child.id
            if len(name) != 1 or name == "_":
                continue
            line = getattr(child, "lineno", None)
            if line is None:
                continue
            if isinstance(child.ctx, ast.Store):
                if name not in first_store:
                    first_store[name] = line
                last_use[name] = max(last_use.get(name, line), line)
            elif isinstance(child.ctx, ast.Load):
                if name in first_store:
                    last_use[name] = max(last_use.get(name, line), line)

    return {
        name: (first_store[name], last_use.get(name, first_store[name]))
        for name in first_store
    }


def _short_public_names(tree: ast.Module, min_len: int) -> list[tuple[int, str]]:
    out = []
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            if is_private(node.name) or is_dunder(node.name):
                continue
            if len(node.name) < min_len:
                out.append((node.lineno, node.name))
    return out


class MeaningfulNames(Commandment):
    number = NUMBER
    name = NAME
    RuleConfig = RuleConfig

    def evaluate(self, codebase, config: RuleConfig) -> CommandmentResult:
        files = [f for f in codebase.files if not f.is_test]
        if not files:
            return self.not_measured()

        nameable = 0
        violations = []

        for source in files:
            tree = parse_file(source)
            if tree is None:
                continue
            nameable += sum(
                1
                for node in ast.walk(tree)
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
            )
            for lineno, name in _short_public_names(tree, config.min_public_name_len):
                violations.append(
                    {
                        "file": source.relpath,
                        "line": lineno,
                        "function": name,
                        "reason": "short_public_name",
                    }
                )

        if nameable == 0:
            return self.not_measured()

        for f in iter_functions(codebase):
            if f.file.is_test:
                continue
            for name, (first, last) in _single_char_live_ranges(f.node).items():
                if last - first > config.live_range_budget:
                    violations.append(
                        {
                            "file": f.file.relpath,
                            "line": first,
                            "function": f.qualname or f.name,
                            "name": name,
                            "reason": "cryptic_name",
                        }
                    )

        kloc = max(sum(f.non_blank_loc for f in files), 1) / 1000
        per_kloc = len(violations) / kloc
        score = clamp(100 - config.slope * per_kloc)
        counts: dict[str, int] = {}
        for v in violations:
            counts[v["reason"]] = counts.get(v["reason"], 0) + 1
        violations.sort(key=lambda v: (v["file"], v["line"]))
        return CommandmentResult(
            number=NUMBER,
            name=NAME,
            metric=round(per_kloc, 2),
            score_contribution=score,
            status="measured",
            detail={**counts, "files": len(files)},
            violations=violations[:50],
        )

    def detect(self, codebase, config: RuleConfig) -> list[Violation] | None:
        files = [f for f in codebase.files if not f.is_test]
        found = []
        nameable = False
        for source in files:
            tree = parse_file(source)
            if tree is None:
                continue
            nameable = nameable or any(isinstance(node, _DEFINITIONS) for node in ast.walk(tree))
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
                        )
                    )
        if not nameable:
            return None
        for f in iter_functions(codebase):
            if not f.file.is_test:
                found.extend(_cryptic_names(f, config.live_range_budget))
        return sorted(found, key=lambda v: (v.file, v.line, v.symbol))


_DEFINITIONS = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
_SCOPES = (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef)


def _bound_in(scope: ast.AST) -> set[str]:
    """The names a nested function, lambda or class binds for itself."""
    bound: set[str] = set()
    if isinstance(scope, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
        args = scope.args
        bound |= {a.arg for a in (*args.posonlyargs, *args.args, *args.kwonlyargs, args.vararg, args.kwarg) if a}
    if not isinstance(scope, ast.Lambda):
        bound |= {
            node.id for node in own_nodes(scope) if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store)
        }
    return bound


def _one_letter_names(function: ast.AST) -> list[ast.Name]:
    """The one-letter names (``_`` aside) of the variables of ``function``'s
    own scope, wherever they are read: a nested scope that binds the name
    has its own, and a comprehension's target is the comprehension's."""
    skip = _comprehension_name_ids(function)
    found: list[ast.Name] = []
    pending: list[tuple[ast.AST, frozenset[str]]] = [(statement, frozenset()) for statement in function.body]
    while pending:
        node, shadowed = pending.pop()
        if isinstance(node, _SCOPES):
            shadowed = shadowed | _bound_in(node)
        elif (
            isinstance(node, ast.Name)
            and len(node.id) == 1
            and node.id != "_"
            and node.id not in shadowed
            and id(node) not in skip
        ):
            found.append(node)
        pending.extend((child, shadowed) for child in ast.iter_child_nodes(node))
    return found


def _cryptic_names(f: FunctionInfo, budget: int) -> list[Violation]:
    """A Violation for each one-letter local of ``f`` whose live range runs
    over ``budget`` statements."""
    names = _one_letter_names(f.node)
    bindings: dict[str, ast.Name] = {}
    for node in names:
        if isinstance(node.ctx, ast.Store):
            first = bindings.get(node.id)
            if first is None or (node.lineno, node.col_offset) < (first.lineno, first.col_offset):
                bindings[node.id] = node
    starts = [first for first, _last in statement_lines(f.file)]
    found = []
    for name, binding in bindings.items():
        last_use = max(node.lineno for node in names if node.id == name)
        live_range = bisect_right(starts, last_use) - bisect_right(starts, binding.lineno)
        if live_range > budget:
            found.append(
                Violation(
                    commandment=NUMBER,
                    reason="cryptic_name",
                    file=f.file.relpath,
                    line=binding.lineno,
                    end_line=binding.end_lineno or binding.lineno,
                    symbol=f.qualname or f.name,
                    detail={"name": name, "live_range": live_range},
                )
            )
    return found
