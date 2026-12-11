"""Commandment 31 — Contain class complexity (WMC).

WMC = sum of cyclomatic complexity over a class's methods (radon).
Mean across classes. Curve: 100 at ≤20, → 0 at ≥60 (linear between).
"""

from __future__ import annotations

from dataclasses import dataclass

from radon.complexity import cc_visit

from ..models import CommandmentResult, Violation
from ._ast_helpers import clamp, iter_classes, mean, methods_of
from ._complexity import cyclomatic
from .base import Commandment

NUMBER = 31
NAME = "Contain class complexity"


@dataclass(frozen=True)
class RuleConfig:
    # Budget from the 80-repository Benchmark (2026-12-11): statement-weighted
    # 80th percentile of the pooled units, 118 WMC (p70 78, p90 206).
    floor: float = 120.0
    ceil: float = 60.0


def _cc_by_class(source_text: str) -> dict[str, dict[str, int]]:
    """Map class name -> {method name -> cyclomatic complexity}."""
    out: dict[str, dict[str, int]] = {}
    try:
        blocks = cc_visit(source_text)
    except Exception:  # noqa: BLE001 - radon may raise broadly
        return out
    for block in blocks:
        classname = getattr(block, "classname", None)
        if classname is None:
            continue
        out.setdefault(classname, {})[block.name] = block.complexity
    return out


class ClassComplexity(Commandment):
    number = NUMBER
    name = NAME
    RuleConfig = RuleConfig

    def evaluate(self, codebase, config: RuleConfig) -> CommandmentResult:
        values = []
        violations = []
        for source, cls in iter_classes(codebase):
            methods = methods_of(cls)
            if not methods:
                continue
            cc_map = _cc_by_class(source.text).get(cls.name, {})
            wmc = sum(cc_map.get(m.name, 1) for m in methods)
            values.append(wmc)
            if wmc > config.floor:
                violations.append(
                    {
                        "file": source.relpath,
                        "line": cls.lineno,
                        "function": cls.name,
                        "wmc": wmc,
                    }
                )

        if not values:
            return self.not_measured()

        m = mean(values)
        if m <= config.floor:
            score = 100.0
        elif m >= config.ceil:
            score = 0.0
        else:
            score = 100.0 * (config.ceil - m) / (config.ceil - config.floor)
        score = clamp(score)
        violations.sort(key=lambda v: v["wmc"], reverse=True)

        return CommandmentResult(
            number=NUMBER,
            name=NAME,
            metric=round(m, 2),
            score_contribution=score,
            status="measured",
            detail={"mean_wmc": round(m, 2), "class_count": len(values)},
            violations=violations[:50],
        )

    def detect(self, codebase, config: RuleConfig) -> list[Violation] | None:
        found = []
        measured = False
        for source, cls in iter_classes(codebase):
            methods = methods_of(cls)
            if not methods:
                continue
            measured = True
            wmc = sum(cyclomatic(m) for m in methods)
            if wmc > config.floor:
                found.append(
                    Violation(
                        commandment=NUMBER,
                        reason="class_too_complex",
                        file=source.relpath,
                        line=cls.lineno,
                        end_line=cls.end_lineno or cls.lineno,
                        symbol=cls.name,
                        detail={"wmc": wmc},
                    )
                )
        return found if measured else None
