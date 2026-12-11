"""Commandment 25 — No magic numbers.

Metric: numeric literals per 1000 LOC, excluding {0, 1, -1}, excluding test files.
Curve:  100 − 2·M.

Score v3 (``detect``) flags the statement instead of counting literals:
``magic_number``, one Violation per statement holding one or more numeric
literals outside ``allowed``; the Span is the statement's own lines (the
header of a compound statement), the symbol the function or class around
it, the detail ``values`` in source order. ``-3`` is the number -3, so
``allowed`` can hold -1. Not magic, because the number is being named or
counted:

- the value of a module-level or class-level assignment to UPPER_CASE names,
  or of an annotated one (``TIMEOUT = 30``, ``backoff: float = 0.25``);
- a parameter's default value;
- a keyword argument of a call assigned at class level: a framework field
  (``name = models.CharField(max_length=100)``);
- the arguments of ``range`` and the bounds of a slice.

``None`` when the Codebase has no statement.
"""

from __future__ import annotations

import ast
from dataclasses import dataclass

from ..models import CommandmentResult, Violation
from ._ast_helpers import clamp, own_lines, parse_file, statement_lines
from .base import Commandment

NUMBER = 25
NAME = "No magic numbers"


@dataclass(frozen=True)
class RuleConfig:
    allowed: frozenset[int] = frozenset({0, 1, -1})
    slope: float = 2.0


def _is_magic(node: ast.AST, allowed: frozenset[int]) -> bool:
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(
        node.value, bool
    ):
        return node.value not in allowed
    return False


class NoMagicNumbers(Commandment):
    number = NUMBER
    name = NAME
    RuleConfig = RuleConfig

    def evaluate(self, codebase, config: RuleConfig) -> CommandmentResult:
        total_loc = 0
        violations = []
        for source in codebase.files:
            if source.is_test:
                continue
            tree = parse_file(source)
            if tree is None:
                continue
            total_loc += source.non_blank_loc
            for node in ast.walk(tree):
                # Skip negative-literal UnaryOp wrappers: handled via the inner Constant.
                if _is_magic(node, config.allowed):
                    # Skip -1 expressed as UnaryOp(USub, Constant(1)).
                    violations.append(
                        {
                            "file": source.relpath,
                            "line": getattr(node, "lineno", 0),
                            "function": "<literal>",
                            "value": node.value,
                        }
                    )

        if total_loc == 0:
            return self.not_measured()

        per_kloc = len(violations) / (total_loc / 1000.0)
        score = clamp(100 - config.slope * per_kloc)

        return CommandmentResult(
            number=NUMBER,
            name=NAME,
            metric=round(per_kloc, 2),
            score_contribution=score,
            status="measured",
            detail={"magic_literals": len(violations), "loc": total_loc},
            violations=violations[:50],
        )

    def detect(self, codebase, config: RuleConfig) -> list[Violation] | None:
        found = []
        judged = False
        for source in codebase.files:
            if source.is_test:
                continue
            tree = parse_file(source)
            if tree is None or not statement_lines(source):
                continue
            judged = True
            found.extend(_magic_statements(tree, source.relpath, config.allowed))
        return sorted(found, key=lambda v: (v.file, v.line)) if judged else None


_FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)


def _number(node: ast.AST) -> int | float | None:
    """The number a literal spells, ``-3`` included; ``None`` for anything else."""
    sign = 1
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
        sign = -1 if isinstance(node.op, ast.USub) else 1
        node = node.operand
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
        return sign * node.value
    return None


def _names_a_constant(statement: ast.stmt) -> bool:
    """An assignment that gives its value a name: annotated, or to UPPER_CASE names."""
    if isinstance(statement, ast.AnnAssign):
        return True
    if not isinstance(statement, ast.Assign):
        return False
    names = [node for target in statement.targets for node in ast.walk(target) if isinstance(node, ast.Name)]
    return bool(names) and all(name.id.isupper() for name in names)


def _counting(node: ast.AST) -> list[ast.AST]:
    """The parts of ``node`` that count rather than mean: the arguments of
    ``range``, the bounds of a slice, a parameter's defaults."""
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "range":
        return list(node.args)
    if isinstance(node, ast.Slice):
        return [part for part in (node.lower, node.upper, node.step) if part is not None]
    if isinstance(node, (*_FUNCTIONS,)):
        return [*node.args.defaults, *(d for d in node.args.kw_defaults if d is not None)]
    return []


def _magic_statements(tree: ast.Module, relpath: str, allowed: frozenset) -> list[Violation]:
    """One Violation per statement of ``tree`` holding a magic number."""
    marked: set[int] = set()  # nodes a parent has exempted
    values: dict[int, list[tuple[int, int, int | float]]] = {}
    statements: dict[int, tuple[ast.stmt, str]] = {}
    # (node, innermost statement, symbol, in a module or class body, exempt)
    pending: list[tuple[ast.AST, ast.stmt | None, str, bool, bool]] = [(tree, None, "", True, False)]
    while pending:
        node, statement, symbol, named_scope, exempt = pending.pop()
        exempt = exempt or id(node) in marked
        if isinstance(node, ast.stmt):
            statement = node
            statements[id(node)] = (node, symbol)
            if named_scope and _names_a_constant(node) and node.value is not None:
                marked.add(id(node.value))
            if named_scope and isinstance(node, ast.Assign) and isinstance(node.value, ast.Call):
                marked.update(id(keyword.value) for keyword in node.value.keywords)
        marked.update(id(part) for part in _counting(node))
        number = _number(node)
        if number is not None:
            if not exempt and number not in allowed and statement is not None:
                values.setdefault(id(statement), []).append((node.lineno, node.col_offset, number))
            continue  # a negative literal is one number, not two
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            symbol = f"{symbol}.{node.name}" if symbol else node.name
            named_scope = isinstance(node, ast.ClassDef)
        elif isinstance(node, ast.Lambda):
            named_scope = False
        pending.extend((child, statement, symbol, named_scope, exempt) for child in ast.iter_child_nodes(node))
    found = []
    for key, numbers in values.items():
        statement, symbol = statements[key]
        line, end_line = own_lines(statement)
        found.append(
            Violation(
                commandment=NUMBER,
                reason="magic_number",
                file=relpath,
                line=line,
                end_line=end_line,
                symbol=symbol,
                detail={"values": [number for *_position, number in sorted(numbers)]},
                column=statement.col_offset,
            )
        )
    return found
