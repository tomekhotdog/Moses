"""Commandment 30 — Pattern parsimony.

Over-engineering detector: the fraction of (eligible) classes that are needless
abstraction machinery — a *lone* abstraction (ABC / @abstractmethod with <=1
in-codebase subclass) or a *tiny* class (<= tiny_method_max non-dunder methods).
Data-ish types (dataclass / Enum / NamedTuple / Exception / Protocol) are excluded
so this never fights C27 (which rewards small data types); implementers of an
in-codebase ABC/Protocol are exempt from the tiny check (Strategy-shaped
indirection is load-bearing), and abstractions themselves are judged by
loneliness only. Curve: 100 - slope*ratio.
"""

from __future__ import annotations

import ast
from collections import Counter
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

NUMBER = 30
NAME = "Pattern parsimony"


@dataclass(frozen=True)
class RuleConfig:
    slope: float = 150.0
    tiny_method_max: int = 1


def _non_dunder_method_count(cls: ast.ClassDef) -> int:
    return sum(1 for m in methods_of(cls) if not is_dunder(m.name))


class PatternParsimony(Commandment):
    number = NUMBER
    name = NAME
    RuleConfig = RuleConfig

    def evaluate(self, codebase, config: RuleConfig) -> CommandmentResult:
        classes = list(iter_classes(codebase))
        names_present = {cls.name for _, cls in classes}
        subclass_count: Counter = Counter()
        for _, cls in classes:
            for b in base_names(cls):
                if b in names_present:
                    subclass_count[b] += 1

        # In-codebase contracts: nominal abstractions plus Protocol classes.
        # Implementing one justifies a method-light class (the Strategy shape),
        # so such implementers are exempt from the tiny check; the contract
        # itself is judged by loneliness only (its job is to be method-light).
        contract_names = {
            cls.name
            for _, cls in classes
            if is_abstraction(cls) or "Protocol" in base_names(cls)
        }

        # An abstraction referenced as a parameter annotation is a load-bearing
        # DIP contract in active use, not speculation — a lone-but-annotated ABC
        # must not be charged, or fixing a C28 concrete_dependency by extracting
        # an interface would mechanically trigger this rule (C28/C30 treaty).
        annotated_names: set[str] = set()
        for f in iter_functions(codebase):
            args = f.node.args
            for arg in [*args.posonlyargs, *args.args, *args.kwonlyargs]:
                ann = arg.annotation
                if isinstance(ann, ast.Name):
                    annotated_names.add(ann.id)
                elif isinstance(ann, ast.Attribute):
                    annotated_names.add(ann.attr)

        eligible = 0
        violations = []
        for source, cls in classes:
            # Data-ish types (incl. Protocol — structural typing, not nominal
            # over-abstraction) legitimately have few methods.
            if is_data_type(cls):
                continue
            eligible += 1
            abstract = is_abstraction(cls)
            implements_contract = bool(set(base_names(cls)) & contract_names)
            tiny = (
                not abstract
                and not implements_contract
                and _non_dunder_method_count(cls) <= config.tiny_method_max
            )
            lone = (
                abstract
                and subclass_count[cls.name] <= 1
                and cls.name not in annotated_names
            )
            if tiny or lone:
                violations.append(
                    {
                        "file": source.relpath,
                        "line": cls.lineno,
                        "function": cls.name,
                        "reason": "lone_abstraction" if lone else "tiny_class",
                    }
                )

        if eligible == 0:
            return self.not_measured()

        m = len(violations) / eligible
        score = clamp(100 - config.slope * m)
        return CommandmentResult(
            number=NUMBER,
            name=NAME,
            metric=round(m, 3),
            score_contribution=score,
            status="measured",
            detail={"over_engineered": len(violations), "eligible_classes": eligible},
            violations=violations[:50],
        )
