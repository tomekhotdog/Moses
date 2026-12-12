"""Commandment 13 — Few parameters.

Flags a function or method (closures included, dunders aside) with
``violation_threshold`` or more parameters, ``self``/``cls`` aside and
``*args``/``**kwargs`` counted; reason ``too_many_parameters``, detail
``params``. The Span is the whole function, so the Complexity Tablet charges
its FunctionMass. ``None`` when the Codebase has no function other than a dunder.
"""

from __future__ import annotations

from dataclasses import dataclass

from ..models import Violation
from ._ast_helpers import is_dunder, iter_functions, param_names
from .base import Commandment

NUMBER = 13
NAME = "Few parameters"


@dataclass(frozen=True)
class RuleConfig:
    violation_threshold: int = 4


class FewParameters(Commandment):
    number = NUMBER
    name = NAME
    RuleConfig = RuleConfig

    def detect(self, codebase, config: RuleConfig) -> list[Violation] | None:
        funcs = [f for f in iter_functions(codebase) if not is_dunder(f.name)]
        if not funcs:
            return None
        found = []
        for f in funcs:
            count = len(param_names(f.node, skip_self=True))
            if count >= config.violation_threshold:
                found.append(
                    Violation(
                        commandment=NUMBER,
                        reason="too_many_parameters",
                        file=f.file.relpath,
                        line=f.lineno,
                        end_line=f.node.end_lineno or f.lineno,
                        symbol=f.qualname or f.name,
                        detail={"params": count},
                    )
                )
        return found
