"""Commandment 31 — Contain class complexity (WMC).

Flags a class whose WMC — the sum of the cyclomatic complexity of its own
methods (see ``_complexity``) — is over ``floor``; reason
``class_too_complex``, detail ``wmc``. The Span is the whole class, so the
Complexity Tablet charges the FunctionMass of every method in it. A class
without methods is not judged; ``None`` when no class is.
"""

from __future__ import annotations

from dataclasses import dataclass


from ..models import Violation
from ._ast_helpers import iter_classes, methods_of
from ._complexity import cyclomatic
from .base import Commandment

NUMBER = 31
NAME = "Contain class complexity"


@dataclass(frozen=True)
class RuleConfig:
    # Budget from the 80-repository Benchmark (2026-12-11): statement-weighted
    # 80th percentile of the pooled units, 118 WMC (p70 78, p90 206).
    floor: float = 120.0


class ClassComplexity(Commandment):
    number = NUMBER
    name = NAME
    RuleConfig = RuleConfig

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
