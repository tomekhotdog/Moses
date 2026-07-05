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
"""

from __future__ import annotations

import ast
from dataclasses import dataclass

from ..models import CommandmentResult
from ._ast_helpers import clamp, is_dunder, is_private, iter_functions, parse_file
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
