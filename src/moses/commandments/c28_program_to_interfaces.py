"""Commandment 28 — Program to interfaces.

Of the parameters annotated with an in-codebase class, what fraction name a
concrete behaviour class (>= min_behavior_methods non-dunder methods, neither a
contract nor a data type) instead of a contract (ABC / Protocol) or a data
concept (dataclass / Enum / NamedTuple / Exception — TinyTypes stay rewarded)?
Curve: 100 - slope * ratio.

Two not_measured gates: no in-codebase contracts at all (the rule judges use of
interfaces you have; C30 owns their absence), and no parameter annotated with
any in-codebase class name. Only NON-TEST functions are scanned, and ``self``/
``cls`` parameters are skipped.

Gaming note: deleting the offending annotations shrinks the denominator and can
flip this rule to not_measured — the ONE hard defense is the Loop's measured-set
invariant (``check_invariants.py accept`` rejects any Iteration whose measured
set shrinks); C30 only indirectly discourages orphaning the class itself.
Known boundary: a concrete class with fewer than ``min_behavior_methods``
non-dunder methods is neither behaviour nor data here, so depending on it goes
unflagged — coherent with the TinyClass treaty (1-method classes are genuinely
ambiguous), but it narrows practical coverage.
"""

from __future__ import annotations

import ast
from dataclasses import dataclass

from ..models import CommandmentResult
from ._ast_helpers import (
    base_names,
    clamp,
    is_abstraction,
    is_data_type,
    is_dunder,
    iter_classes,
    iter_functions,
    methods_of,
)
from .base import Commandment

NUMBER = 28
NAME = "Program to interfaces"


@dataclass(frozen=True)
class RuleConfig:
    slope: float = 150.0
    min_behavior_methods: int = 2


def _non_dunder_method_count(cls: ast.ClassDef) -> int:
    return sum(1 for m in methods_of(cls) if not is_dunder(m.name))


def _annotation_name(annotation: ast.expr | None) -> str | None:
    if isinstance(annotation, ast.Name):
        return annotation.id
    if isinstance(annotation, ast.Attribute):
        return annotation.attr
    return None


def _annotated_param_names(node) -> list[str]:
    """Bare-Name/Attribute annotation names on the function's parameters,
    skipping any parameter named self/cls."""
    args = node.args
    names = []
    for arg in [*args.posonlyargs, *args.args, *args.kwonlyargs]:
        if arg.arg in ("self", "cls"):
            continue
        name = _annotation_name(arg.annotation)
        if name is not None:
            names.append(name)
    return names


class ProgramToInterfaces(Commandment):
    number = NUMBER
    name = NAME
    RuleConfig = RuleConfig

    def evaluate(self, codebase, config: RuleConfig) -> CommandmentResult:
        contracts: set[str] = set()
        data: set[str] = set()
        concrete_behavior: set[str] = set()
        for _, cls in iter_classes(codebase):
            if is_abstraction(cls) or "Protocol" in base_names(cls):
                contracts.add(cls.name)
            elif is_data_type(cls):
                data.add(cls.name)
            elif _non_dunder_method_count(cls) >= config.min_behavior_methods:
                concrete_behavior.add(cls.name)

        if not contracts:
            return self.not_measured()

        in_codebase = contracts | data | concrete_behavior
        denominator = 0
        violations = []
        for f in iter_functions(codebase):
            if f.file.is_test:
                continue
            for name in _annotated_param_names(f.node):
                if name not in in_codebase:
                    continue
                denominator += 1
                if name in concrete_behavior:
                    violations.append(
                        {
                            "file": f.file.relpath,
                            "line": f.lineno,
                            "function": f.qualname or f.name,
                            "reason": "concrete_dependency",
                            "annotation": name,
                        }
                    )

        if denominator == 0:
            return self.not_measured()

        m = len(violations) / denominator
        score = clamp(100 - config.slope * m)
        return CommandmentResult(
            number=NUMBER,
            name=NAME,
            metric=round(m, 3),
            score_contribution=score,
            status="measured",
            detail={
                "concrete": len(violations),
                "class_annotated_params": denominator,
                "contracts": len(contracts),
            },
            violations=violations[:50],
        )
