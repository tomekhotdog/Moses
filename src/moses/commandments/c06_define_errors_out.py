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


def _own_raised_types(nodes: list[ast.AST]) -> set[str]:
    types: set[str] = set()
    for node in nodes:
        exc = node.exc if isinstance(node, ast.Raise) else None
        if isinstance(exc, ast.Call):
            exc = exc.func
        if isinstance(exc, ast.Name):
            types.add(exc.id)
        elif isinstance(exc, ast.Attribute):
            types.add(exc.attr)
    return types


def _mixes_none_and_values(nodes: list[ast.AST]) -> bool:
    """Some ``return`` gives a value and another gives None. A generator's bare
    ``return`` only ends the stream."""
    if any(isinstance(node, (ast.Yield, ast.YieldFrom)) for node in nodes):
        return False
    returned = [node.value for node in nodes if isinstance(node, ast.Return)]
    nones = [v for v in returned if v is None or (isinstance(v, ast.Constant) and v.value is None)]
    return bool(nones) and len(nones) < len(returned)


def _declares_none(function: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    """The return annotation says None can come back (``X | None``,
    ``Optional[X]``): the caller has been told."""
    returns = function.returns
    if returns is None:
        return False
    if isinstance(returns, ast.Constant) and isinstance(returns.value, str):
        return "None" in returns.value or "Optional" in returns.value
    return any(
        (isinstance(node, ast.Constant) and node.value is None)
        or (isinstance(node, ast.Name) and node.id == "Optional")
        or (isinstance(node, ast.Attribute) and node.attr == "Optional")
        for node in ast.walk(returns)
    )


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
            if _mixes_none_and_values(nodes) and not _declares_none(f.node):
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
