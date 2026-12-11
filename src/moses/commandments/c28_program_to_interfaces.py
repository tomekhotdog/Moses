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

Score v3 (``detect``) flags the signature, reason ``concrete_dependency``, one
Violation per parameter that asks for a concrete behaviour class. The Span is
the ``def`` statement (the function is not long or tangled because of what
its parameters are called), the detail ``parameter`` and ``annotation``.
Against ``evaluate``:

- a class is the one its module and name say it is (``ClassIndex``): an
  annotation naming a framework's class that happens to share a name with one
  of ours is not counted, and two classes of one name are told apart;
- ``X | None``, ``Optional[X]``, ``Union[X, Y]`` and a quoted annotation ask
  for ``X``; ``list[X]`` does not;
- a method that takes another instance of its own class (``merge(self,
  other: "Store")``) depends on nothing it did not already know, and is
  neither flagged nor counted.

The two gates stand, returned as ``None``: no contract in the Codebase, or no
parameter that asks for a class of the Codebase.
"""

from __future__ import annotations

import ast
from dataclasses import dataclass

from ..models import CommandmentResult, Violation
from ._ast_helpers import (
    base_names,
    clamp,
    def_span,
    is_abstraction,
    is_data_type,
    is_dunder,
    iter_classes,
    iter_functions,
    methods_of,
)
from ._class_index import ClassIndex, ClassKey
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


_CONTRACT, _DATA, _BEHAVIOUR = "contract", "data", "behaviour"


def _kinds(index: ClassIndex, config: RuleConfig) -> dict[ClassKey, str]:
    """What each class of the Codebase is to a signature that names it. A
    class with fewer than ``min_behavior_methods`` methods is none of the
    three."""
    kinds: dict[ClassKey, str] = {}
    for entry in index.classes:
        if entry.key in kinds:
            continue
        if is_abstraction(entry.node) or "Protocol" in base_names(entry.node):
            kinds[entry.key] = _CONTRACT
        elif is_data_type(entry.node):
            kinds[entry.key] = _DATA
        elif _non_dunder_method_count(entry.node) >= config.min_behavior_methods:
            kinds[entry.key] = _BEHAVIOUR
    return kinds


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

    def detect(self, codebase, config: RuleConfig) -> list[Violation] | None:
        index = ClassIndex.of(codebase)
        kinds = _kinds(index, config)
        if _CONTRACT not in kinds.values():
            return None
        found = []
        asked = 0
        for f in iter_functions(codebase):
            if f.file.is_test:
                continue
            args = f.node.args
            line, end_line = def_span(f.node)
            own_class = index.defined(f.file, f.qualname.rpartition(".")[0])
            for arg in [*args.posonlyargs, *args.args, *args.kwonlyargs]:
                if arg.arg in ("self", "cls"):
                    continue
                for key in index.resolve_annotation(arg.annotation, f.file):
                    if key not in kinds or key == own_class:
                        continue  # not a class of ours, or the method's own class
                    asked += 1
                    if kinds[key] == _BEHAVIOUR:
                        found.append(
                            Violation(
                                commandment=NUMBER,
                                reason="concrete_dependency",
                                file=f.file.relpath,
                                line=line,
                                end_line=end_line,
                                symbol=f.qualname or f.name,
                                detail={"parameter": arg.arg, "annotation": ".".join(key)},
                            )
                        )
        return sorted(found, key=lambda v: (v.file, v.line)) if asked else None
