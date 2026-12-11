"""Commandment 2 — Loose coupling (CBO).

Per class: count distinct *imported* names referenced inside the class body.
Mean across classes. Curve: 100 at M ≤ 14, → 0 at M ≥ 20 (linear between).

Score v3 (``detect``) flags a class that refers to more than ``floor``
distinct imported names, ``high_coupling``, at its coupling sites: one
Violation per statement of the class that uses a counted imported name
itself, with that statement as its Span and detail ``cbo`` (the class's
count) and ``names`` (the imported names the statement uses). A compound
statement uses what its header holds: a ``def`` its decorators and
signature, a ``class`` its bases, a ``try`` the types its handlers catch.
The Span is the evidence, not the container: spanning the whole class made
the share measure the size of a few large classes (in requests, 0.32 of all
statements from five classes).

Names imported from ``typing``, ``typing_extensions`` and
``collections.abc`` are not counted: they are the vocabulary of
annotations, and annotating a class must not make it look entangled. A class
nested in another is judged on its own and also counts toward the class that
holds it; its statements are its own, charged only when it is flagged
itself. ``None`` when the Codebase has no class.
"""

from __future__ import annotations

import ast
from dataclasses import dataclass

from ..models import CommandmentResult, Violation
from ._ast_helpers import clamp, iter_classes, mean, own_lines, parse_file, walk_with_symbol
from .base import Commandment

NUMBER = 2
NAME = "Loose coupling"


@dataclass(frozen=True)
class RuleConfig:
    # Budget from the 80-repository Benchmark (2026-12-11): statement-weighted
    # 80th percentile of the pooled units, 23 (p70 16, p90 34).
    floor: float = 23.0
    ceil: float = 20.0


def _imported_names(tree: ast.Module) -> set[str]:
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                names.add((alias.asname or alias.name).split(".")[0])
        elif isinstance(node, ast.ImportFrom):
            for alias in node.names:
                names.add(alias.asname or alias.name)
    return names


def _referenced_imports(cls: ast.ClassDef, imports: set[str]) -> set[str]:
    used: set[str] = set()
    for node in ast.walk(cls):
        if isinstance(node, ast.Name) and node.id in imports:
            used.add(node.id)
        elif isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
            if node.value.id in imports:
                used.add(node.value.id)
    return used


_VOCABULARY = frozenset({"typing", "typing_extensions", "collections.abc"})


def _coupling_names(tree: ast.Module) -> set[str]:
    """The imported names that tie a class to another module: all of them but
    the vocabulary of annotations (``Any``, ``Callable``, ``Iterator``)."""
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(
                (alias.asname or alias.name).split(".")[0]
                for alias in node.names
                if alias.name not in _VOCABULARY
            )
        elif isinstance(node, ast.ImportFrom) and not (node.level == 0 and node.module in _VOCABULARY):
            names.update(alias.asname or alias.name for alias in node.names)
    return names


class LooseCoupling(Commandment):
    number = NUMBER
    name = NAME
    RuleConfig = RuleConfig

    def evaluate(self, codebase, config: RuleConfig) -> CommandmentResult:
        cbos = []
        violations = []
        imports_by_file: dict[str, set[str]] = {}
        for source in codebase.files:
            tree = parse_file(source)
            if tree is None:
                continue
            imports_by_file[source.relpath] = _imported_names(tree)

        for source, cls in iter_classes(codebase):
            imports = imports_by_file.get(source.relpath, set())
            cbo = len(_referenced_imports(cls, imports))
            cbos.append(cbo)
            if cbo > config.floor:
                violations.append(
                    {
                        "file": source.relpath,
                        "line": cls.lineno,
                        "function": cls.name,
                        "cbo": cbo,
                    }
                )

        if not cbos:
            return self.not_measured()

        m = mean(cbos)
        if m <= config.floor:
            score = 100.0
        elif m >= config.ceil:
            score = 0.0
        else:
            score = 100.0 * (config.ceil - m) / (config.ceil - config.floor)
        score = clamp(score)
        violations.sort(key=lambda v: v["cbo"], reverse=True)

        return CommandmentResult(
            number=NUMBER,
            name=NAME,
            metric=round(m, 2),
            score_contribution=score,
            status="measured",
            detail={"mean_cbo": round(m, 2), "class_count": len(cbos)},
            violations=violations[:50],
        )

    def detect(self, codebase, config: RuleConfig) -> list[Violation] | None:
        found = []
        judged = False
        for source in codebase.files:
            tree = parse_file(source)
            if tree is None:
                continue
            imports = _coupling_names(tree)
            for symbol, node in walk_with_symbol(tree):
                if not isinstance(node, ast.ClassDef):
                    continue
                judged = True
                cbo = len(_referenced_imports(node, imports))
                if cbo <= config.floor:
                    continue
                for site_symbol, statement, names in _coupling_sites(node, symbol, imports):
                    line, end_line = own_lines(statement)
                    found.append(
                        Violation(
                            commandment=NUMBER,
                            reason="high_coupling",
                            file=source.relpath,
                            line=line,
                            end_line=end_line,
                            symbol=site_symbol,
                            detail={"cbo": cbo, "names": names},
                            column=statement.col_offset,
                        )
                    )
        return sorted(found, key=lambda v: (v.file, v.line, v.column)) if judged else None


def _child_statements(node: ast.AST) -> list[ast.stmt]:
    """The statements directly inside ``node``: its bodies, and the bodies of
    its ``except`` handlers and ``case`` clauses."""
    found = []
    pending = list(ast.iter_child_nodes(node))
    while pending:
        child = pending.pop()
        if isinstance(child, ast.stmt):
            found.append(child)
        elif isinstance(child, (ast.ExceptHandler, ast.match_case)):
            pending.extend(ast.iter_child_nodes(child))
    return found


def _own_names(statement: ast.stmt, imports: set[str]) -> list[str]:
    """The imported names ``statement`` uses itself, not through a statement
    inside it: the header of a compound statement, the handlers' types of a
    ``try``. Counted as ``_referenced_imports`` counts them."""
    used: set[str] = set()
    pending = [child for child in ast.iter_child_nodes(statement) if not isinstance(child, ast.stmt)]
    while pending:
        node = pending.pop()
        if isinstance(node, ast.Name) and node.id in imports:
            used.add(node.id)
        pending.extend(child for child in ast.iter_child_nodes(node) if not isinstance(child, ast.stmt))
    return sorted(used)


def _coupling_sites(cls: ast.ClassDef, symbol: str, imports: set[str]):
    """(symbol, statement, names) for each statement of ``cls`` that uses an
    imported name: the class statement, and every statement in its body down
    to, but not into, a class nested in it."""
    pending: list[tuple[ast.stmt, str]] = [(cls, symbol)]
    while pending:
        statement, scope = pending.pop()
        names = _own_names(statement, imports)
        if names:
            yield scope, statement, names
        if isinstance(statement, ast.ClassDef) and statement is not cls:
            continue
        for child in _child_statements(statement):
            inner = scope
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                inner = f"{scope}.{child.name}"
            pending.append((child, inner))
