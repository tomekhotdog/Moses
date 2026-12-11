"""Commandment 6 — Define errors out of existence.

Per public function: distinct exception types raised + nullable return paths
(`return None` branches when other branches return values). Mean.
Curve: 100 − 50·M (0 at ≥ 2).
"""

from __future__ import annotations

import ast
from dataclasses import dataclass

from ..models import CommandmentResult, Violation
from ._ast_helpers import clamp, is_private, iter_functions, mean, own_nodes
from .base import Commandment

NUMBER = 6
NAME = "Define errors out of existence"


@dataclass(frozen=True)
class RuleConfig:
    slope: float = 50.0
    # Distinct exception types at which a function's callers have too much to handle.
    raise_budget: int = 3


def _raised_types(node) -> set[str]:
    types: set[str] = set()
    for child in ast.walk(node):
        if isinstance(child, ast.Raise) and child.exc is not None:
            exc = child.exc
            if isinstance(exc, ast.Call) and isinstance(exc.func, ast.Name):
                types.add(exc.func.id)
            elif isinstance(exc, ast.Name):
                types.add(exc.id)
    return types


def _has_nullable_return_mix(node) -> bool:
    returns_value = False
    returns_none = False
    for child in ast.walk(node):
        if isinstance(child, ast.Return):
            if child.value is None:
                returns_none = True
            elif isinstance(child.value, ast.Constant) and child.value.value is None:
                returns_none = True
            else:
                returns_value = True
    return returns_value and returns_none


# The two helpers above serve the v2 score, which plan 3 retires; the ones
# below serve ``detect``, which judges each function on its own statements.


def _own_raised_types(nodes: list[ast.AST]) -> set[str]:
    """The kinds of exception the function raises itself. Raising a name the
    function bound (``raise error``, ``raise last``) passes on a failure that
    happened elsewhere; it is not a new kind."""
    bound = {node.name for node in nodes if isinstance(node, ast.ExceptHandler)}
    bound |= {n.id for n in nodes if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)}
    types: set[str] = set()
    for node in nodes:
        exc = node.exc if isinstance(node, ast.Raise) else None
        if isinstance(exc, ast.Call):
            exc = exc.func
        if isinstance(exc, ast.Name) and exc.id not in bound:
            types.add(exc.id)
        elif isinstance(exc, ast.Attribute):
            types.add(exc.attr)
    return types


def _is_none(value: ast.expr | None) -> bool:
    return value is None or (isinstance(value, ast.Constant) and value.value is None)


def _passed_through(function: ast.FunctionDef | ast.AsyncFunctionDef, nodes) -> set[int]:
    """ids of the ``return None`` statements directly under ``if <parameter>
    is None:`` — the function hands a missing argument back, it does not fail."""
    args = function.args
    parameters = {a.arg for a in (*args.posonlyargs, *args.args, *args.kwonlyargs)}
    passed: set[int] = set()
    for node in nodes:
        test = node.test if isinstance(node, ast.If) else None
        if (
            isinstance(test, ast.Compare)
            and isinstance(test.left, ast.Name)
            and test.left.id in parameters
            and len(test.ops) == 1
            and isinstance(test.ops[0], ast.Is)
            and _is_none(test.comparators[0])
        ):
            passed.update(id(s) for s in node.body if isinstance(s, ast.Return))
    return passed


def _mixes_none_and_values(function, nodes: list[ast.AST]) -> bool:
    """Some ``return`` gives a value and another gives None. A generator's bare
    ``return`` only ends the stream."""
    if any(isinstance(node, (ast.Yield, ast.YieldFrom)) for node in nodes):
        return False
    returns = [node for node in nodes if isinstance(node, ast.Return)]
    passed = _passed_through(function, nodes)
    nones = [r for r in returns if _is_none(r.value) and id(r) not in passed]
    return bool(nones) and any(not _is_none(r.value) for r in returns)


def _allows_none(annotation: ast.expr | None) -> bool:
    """The annotation says None can come back: ``None``, ``X | None``,
    ``Optional[X]``, ``Union[X, None]``, also when written as a string."""
    if annotation is None:
        return False
    if isinstance(annotation, ast.Constant):
        if isinstance(annotation.value, str):
            try:
                return _allows_none(ast.parse(annotation.value, mode="eval").body)
            except SyntaxError:
                return False
        return annotation.value is None
    if isinstance(annotation, ast.BinOp) and isinstance(annotation.op, ast.BitOr):
        return _allows_none(annotation.left) or _allows_none(annotation.right)
    if isinstance(annotation, ast.Subscript):
        generic = annotation.value
        name = generic.attr if isinstance(generic, ast.Attribute) else getattr(generic, "id", "")
        if name == "Optional":
            return True
        if name == "Union":
            members = annotation.slice
            return any(_allows_none(m) for m in getattr(members, "elts", [members]))
    return False


class DefineErrorsOut(Commandment):
    number = NUMBER
    name = NAME
    RuleConfig = RuleConfig

    def evaluate(self, codebase, config: RuleConfig) -> CommandmentResult:
        scores = []
        violations = []
        for f in iter_functions(codebase):
            if is_private(f.name):
                continue
            raised = len(_raised_types(f.node))
            nullable = 1 if _has_nullable_return_mix(f.node) else 0
            failure_modes = raised + nullable
            scores.append(failure_modes)
            if failure_modes >= 2:
                violations.append(
                    {
                        "file": f.file.relpath,
                        "line": f.lineno,
                        "function": f.qualname or f.name,
                        "failure_modes": failure_modes,
                    }
                )

        if not scores:
            return self.not_measured()

        m = mean(scores)
        score = clamp(100 - config.slope * m)
        violations.sort(key=lambda v: v["failure_modes"], reverse=True)

        return CommandmentResult(
            number=NUMBER,
            name=NAME,
            metric=round(m, 2),
            score_contribution=score,
            status="measured",
            detail={"mean_failure_modes": round(m, 2), "function_count": len(scores)},
            violations=violations[:50],
        )

    def detect(self, codebase, config: RuleConfig) -> list[Violation] | None:
        functions = list(iter_functions(codebase))
        if not functions:
            return None
        found = []
        for f in functions:
            nodes = list(own_nodes(f.node))
            raised = _own_raised_types(nodes)
            reasons: list[tuple[str, dict]] = []
            if _mixes_none_and_values(f.node, nodes) and not _allows_none(f.node.returns):
                reasons.append(("mixed_none_return", {}))
            if len(raised) >= config.raise_budget:
                reasons.append(("wide_raise_surface", {"raises": sorted(raised)}))
            found.extend(
                Violation(
                    commandment=NUMBER,
                    reason=reason,
                    file=f.file.relpath,
                    line=f.lineno,
                    end_line=f.node.end_lineno or f.lineno,
                    symbol=f.qualname or f.name,
                    detail=detail,
                )
                for reason, detail in reasons
            )
        return sorted(found, key=lambda v: (v.file, v.line))
