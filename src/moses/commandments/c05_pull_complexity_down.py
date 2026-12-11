"""Commandment 5 — Pull complexity downward.

Metric: mean count of required (no-default) public params per public function
(including methods and nested functions). Curve: 100 − 20·max(0, M − 1).

Score v3 (``detect``) flags the function instead of averaging:
``too_many_required`` for a public function (not private, not a dunder) whose
caller must supply more than ``required_budget`` arguments, ``self`` and
``cls`` aside. Parameters with defaults, ``*args`` and ``**kwargs`` are
decisions the function has taken for its caller and are not counted. The Span
is the ``def`` statement: the function is not long or tangled because of what
it asks for. ``None`` when the Codebase has no public function.

Left alone, from the Benchmark samples: a closure (only the function around
it calls it; 22 of django's 460 hits before), and a method that overrides one
of a class of the Codebase above it (162 of django's 460: each subclass of a
migration operation repeats ``database_backwards(app_label, schema_editor,
from_state, to_state)``; the base that chose the signature is still flagged).
A method of a class with a base from outside the Codebase may be filling in
a framework's signature (an ASGI ``app(scope, receive, send)``); that cannot
be seen here, and it is flagged.
"""

from __future__ import annotations

from dataclasses import dataclass

from ..models import CommandmentResult, Violation
from ._ast_helpers import (
    clamp,
    def_span,
    is_closure,
    is_dunder,
    is_private,
    iter_functions,
    mean,
    required_param_count,
)
from ._class_index import ClassIndex
from .base import Commandment

NUMBER = 5
NAME = "Pull complexity downward"


@dataclass(frozen=True)
class RuleConfig:
    budget: float = 1.0
    slope: float = 20.0
    # Score v3: flagged above this many required parameters, so at four or
    # more (``evaluate`` lists a function at 3 or more). At 2, #5 ordered the
    # Corpus pairs 2 right and 7 wrong: clean solutions split the work into
    # functions of three parameters, where the primitive ones do it inline.
    required_budget: int = 3


class PullComplexityDown(Commandment):
    number = NUMBER
    name = NAME
    RuleConfig = RuleConfig

    def evaluate(self, codebase, config: RuleConfig) -> CommandmentResult:
        counts = []
        violations = []
        for f in iter_functions(codebase):
            if is_private(f.name) or is_dunder(f.name):
                continue
            n = required_param_count(f.node, skip_self=True)
            counts.append(n)
            if n >= 3:
                violations.append(
                    {
                        "file": f.file.relpath,
                        "line": f.lineno,
                        "function": f.qualname or f.name,
                        "required_params": n,
                    }
                )

        if not counts:
            return self.not_measured()

        m = mean(counts)
        score = clamp(100 - config.slope * max(0, m - config.budget))
        violations.sort(key=lambda v: v["required_params"], reverse=True)

        return CommandmentResult(
            number=NUMBER,
            name=NAME,
            metric=round(m, 2),
            score_contribution=score,
            status="measured",
            detail={"mean_required_params": round(m, 2), "function_count": len(counts)},
            violations=violations[:50],
        )

    def detect(self, codebase, config: RuleConfig) -> list[Violation] | None:
        index = ClassIndex.of(codebase)
        found = []
        judged = False
        for f in iter_functions(codebase):
            if is_private(f.name) or is_dunder(f.name) or is_closure(f):
                continue
            judged = True
            required = required_param_count(f.node, skip_self=True)
            if required > config.required_budget and not index.overrides(f.file, f.qualname):
                line, end_line = def_span(f.node)
                found.append(
                    Violation(
                        commandment=NUMBER,
                        reason="too_many_required",
                        file=f.file.relpath,
                        line=line,
                        end_line=end_line,
                        symbol=f.qualname or f.name,
                        detail={"required": required},
                        column=f.node.col_offset,
                    )
                )
        return sorted(found, key=lambda v: (v.file, v.line)) if judged else None
