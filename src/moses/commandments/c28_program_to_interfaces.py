"""Commandment 28 — Program to interfaces.

Flags a signature that asks for a concrete behaviour class of the Codebase,
reason ``concrete_dependency``, one Violation per such parameter of a
function of a non-test file (``self``/``cls`` aside). The Span is the ``def``
statement (the function is not long or tangled because of what its
parameters are called), the symbol the function, the detail ``parameter``
and ``annotation``.

Each class of the Codebase is one of three kinds to a signature that names
it: a contract (an abstraction or a ``Protocol``), a data type (dataclass /
Enum / NamedTuple / Exception — TinyTypes stay rewarded), or a behaviour
class (``min_behavior_methods`` or more non-dunder methods, neither of the
others). How a parameter is read:

- a class is the one its module and name say it is (``ClassIndex``): an
  annotation naming a framework's class that happens to share a name with one
  of ours is not counted, and two classes of one name are told apart;
- ``X | None``, ``Optional[X]``, ``Union[X, Y]`` and a quoted annotation ask
  for ``X``; ``list[X]`` does not;
- a method that takes another instance of its own class (``merge(self,
  other: "Store")``) depends on nothing it did not already know, and is
  neither flagged nor counted.

Two gates, returned as ``None``: no contract in the Codebase (the rule
judges the use of interfaces you have; #30 owns their absence), and no
parameter that asks for a class of one of the three kinds.

Gaming note: deleting the offending annotations can close the second gate
and turn this rule ``not_measured`` — the one hard defence is the Loop's
MeasuredSet invariant (``check_invariants.py accept`` rejects any Iteration
whose measured set shrinks); #30 only indirectly discourages orphaning the
class itself. Known boundary: a concrete class with fewer than
``min_behavior_methods`` non-dunder methods is none of the three kinds, so
depending on it goes unflagged — coherent with the TinyClass treaty
(1-method classes are genuinely ambiguous), but it narrows practical
coverage.
"""

from __future__ import annotations

import ast
from dataclasses import dataclass

from ..models import Violation
from ._ast_helpers import (
    base_names,
    def_span,
    is_abstraction,
    is_data_type,
    is_dunder,
    iter_functions,
    methods_of,
)
from ._class_index import ClassIndex, ClassKey
from .base import Commandment

NUMBER = 28
NAME = "Program to interfaces"


@dataclass(frozen=True)
class RuleConfig:
    min_behavior_methods: int = 2


def _non_dunder_method_count(cls: ast.ClassDef) -> int:
    return sum(1 for m in methods_of(cls) if not is_dunder(m.name))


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
