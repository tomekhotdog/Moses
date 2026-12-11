"""Commandment 27 — Data over primitives (Domain Surface Ratio).

Score each public, annotated type slot (parameter, return, class attribute) on a
domain-richness scale: a Concept (class/NewType/Enum/dataclass/value type) = 1.0,
a weak type (Literal) = 0.5, a Primitive (str/int/.../Any/bare container) = 0.0.
Containers score by their type arguments: list[X] -> score(X); dict[K, V] ->
min(score(K), score(V)); Optional[X] -> score(X). The Metric is the mean across
qualifying slots — the Domain Surface Ratio. Curve: 100 * DSR / TARGET_RATIO.

Score v3 (``detect``) flags the signature instead of averaging, over the
public functions ``evaluate`` scores (not private, not dunders, not property
accessors), closures aside (only the function around one calls it):

- ``untyped_signature``: a parameter has no annotation (``self``/``cls``,
  ``*args`` and ``**kwargs`` aside), detail ``parameters``;
- ``primitive_signature``: every parameter is annotated and the mean score of
  the function's Slots is below ``violation_threshold``, detail
  ``domain_score`` and ``worst_type``. The Slots are those ``evaluate``
  scores: annotated parameters, and the return unless it should be primitive
  (``-> None``, ``is_x -> bool``, ``count -> int``).

The Span is the ``def`` statement: the function is not long or tangled
because of what its parameters are called. ``None`` when the Codebase has no
annotated Slot at all (``evaluate``'s gate): a repository that never adopted
annotations is not judged on them.
"""

from __future__ import annotations

import ast
from dataclasses import dataclass

from ..models import CommandmentResult, Violation
from ._ast_helpers import (
    FunctionInfo,
    clamp,
    def_span,
    is_closure,
    is_dunder,
    is_private,
    iter_classes,
    iter_functions,
    mean,
    parse_file,
)
from .base import Commandment

NUMBER = 27
NAME = "Data over primitives"


@dataclass(frozen=True)
class RuleConfig:
    target_ratio: float = 0.6  # DSR earning full marks (opinionated, calibration-pending)
    violation_threshold: float = 0.5  # functions whose mean slot score is below this are flagged

PRIMITIVE_NAMES = frozenset(
    {"str", "int", "float", "bool", "bytes", "complex", "bytearray", "object", "Any", "None", "NoneType"}
)
BARE_CONTAINER_NAMES = frozenset(
    {"dict", "list", "tuple", "set", "frozenset", "Dict", "List", "Tuple", "Set", "FrozenSet"}
)
SEQUENCE_CONTAINERS = frozenset(
    {"list", "set", "frozenset", "Sequence", "Iterable", "Collection", "MutableSequence",
     "AbstractSet", "Iterator", "List", "Set", "FrozenSet"}
)
MAPPING_CONTAINERS = frozenset(
    {"dict", "Mapping", "MutableMapping", "DefaultDict", "OrderedDict", "Dict"}
)
TUPLE_CONTAINERS = frozenset({"tuple", "Tuple"})
# A bare (unparameterised) name in any of these sets is type-erased -> 0.0.
ERASED_NAMES = (
    PRIMITIVE_NAMES | BARE_CONTAINER_NAMES | SEQUENCE_CONTAINERS
    | MAPPING_CONTAINERS | TUPLE_CONTAINERS | frozenset({"Callable"})
)
TRANSPARENT_WRAPPERS = frozenset(
    {"Annotated", "Final", "ClassVar", "Required", "NotRequired", "ReadOnly"}
)


def _is_none(node: ast.expr) -> bool:
    return isinstance(node, ast.Constant) and node.value is None


def _flatten_union(node: ast.expr) -> list[ast.expr]:
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr):
        return _flatten_union(node.left) + _flatten_union(node.right)
    return [node]


def _container_name(value: ast.expr) -> str | None:
    if isinstance(value, ast.Name):
        return value.id
    if isinstance(value, ast.Attribute):
        return value.attr
    return None


def _slice_args(node: ast.Subscript) -> list[ast.expr]:
    s = node.slice
    if isinstance(s, ast.Tuple):
        return list(s.elts)
    return [s]


def _classify_subscript(node: ast.Subscript) -> float:
    name = _container_name(node.value)
    if name is None:
        return 1.0
    args = _slice_args(node)
    if name == "Optional":
        return classify_annotation(args[0]) if args else 0.0
    if name == "Union":
        members = [a for a in args if not _is_none(a)]
        return min((classify_annotation(m) for m in members), default=0.0)
    if name in TRANSPARENT_WRAPPERS:
        # Annotated[T, ...]/Final[T]/ClassVar[T] are transparent: score by T.
        return classify_annotation(args[0]) if args else 0.0
    if name == "Callable":
        # Score a callable by its return type (last arg); params are contravariant.
        return classify_annotation(args[-1]) if args else 1.0
    if name == "Literal":
        return 0.5
    if name in SEQUENCE_CONTAINERS:
        return classify_annotation(args[0]) if args else 0.0
    if name in MAPPING_CONTAINERS:
        if len(args) >= 2:
            return min(classify_annotation(args[0]), classify_annotation(args[1]))
        return 0.0
    if name in TUPLE_CONTAINERS:
        real = [a for a in args if not (isinstance(a, ast.Constant) and a.value is Ellipsis)]
        return min((classify_annotation(a) for a in real), default=0.0)
    if name in PRIMITIVE_NAMES:
        return 0.0
    return 1.0  # an unrecognised generic like Result[Order] is a concept


def classify_annotation(node: ast.expr | None) -> float:
    """Domain-richness of one annotation in [0, 1]; None means 'unannotated' -> 0."""
    if node is None:
        return 0.0
    if isinstance(node, ast.Constant):
        if node.value is None:
            return 0.0
        if isinstance(node.value, str):  # forward ref, e.g. x: "Order"
            if node.value in PRIMITIVE_NAMES or node.value in BARE_CONTAINER_NAMES:
                return 0.0
            return 1.0
        return 0.0
    if isinstance(node, ast.Name):
        return 0.0 if node.id in ERASED_NAMES else 1.0
    if isinstance(node, ast.Attribute):
        return 0.0 if node.attr in PRIMITIVE_NAMES else 1.0
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr):
        members = [m for m in _flatten_union(node) if not _is_none(m)]
        return min((classify_annotation(m) for m in members), default=0.0)
    if isinstance(node, ast.Subscript):
        return _classify_subscript(node)
    return 1.0


PREDICATE_PREFIXES = ("is_", "has_", "can_", "should_", "was_", "are_")
COUNT_NAMES = frozenset({"count", "size", "length", "len", "index", "n", "num", "total"})


def _is_property_or_setter(node: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    for dec in node.decorator_list:
        if isinstance(dec, ast.Name) and dec.id == "property":
            return True
        if isinstance(dec, ast.Attribute) and dec.attr in ("setter", "getter", "deleter"):
            return True
    return False


def _param_annotations(node: ast.FunctionDef | ast.AsyncFunctionDef) -> list[ast.expr | None]:
    args = node.args
    all_args = list(args.posonlyargs) + list(args.args) + list(args.kwonlyargs)
    if all_args and all_args[0].arg in ("self", "cls"):
        all_args = all_args[1:]
    if args.vararg:
        all_args.append(args.vararg)
    if args.kwarg:
        all_args.append(args.kwarg)
    return [a.annotation for a in all_args]


def _exempt_return(name: str, ret: ast.expr | None) -> bool:
    # An unannotated return still counts toward coverage surface (handled by caller),
    # so it is NOT exempt here.
    if ret is None:
        return False
    # `-> None` is the correct type for a command/procedure, not primitive obsession.
    if isinstance(ret, ast.Constant) and ret.value is None:
        return True
    if isinstance(ret, ast.Constant) and ret.value == "None":
        # A quoted forward ref `-> "None"` is still a None-returning procedure.
        return True
    if isinstance(ret, ast.Name) and ret.id == "None":
        # Pre-3.8 NameConstant compatibility (dead on 3.8+ but kept defensively).
        return True
    if isinstance(ret, ast.Name):
        # Predicate bools and count ints are legitimately primitive.
        if ret.id == "bool" and name.startswith(PREDICATE_PREFIXES):
            return True
        if ret.id == "int" and (name in COUNT_NAMES or name.startswith(("count_", "num_"))):
            return True
    return False


def _domain_vocab_density(codebase) -> float:
    defs = 0
    for source in codebase.files:
        if source.is_test:
            continue
        tree = parse_file(source)
        if tree is None:
            continue
        for n in ast.walk(tree):
            if isinstance(n, ast.ClassDef):
                defs += 1
            elif isinstance(n, ast.Assign) and isinstance(n.value, ast.Call):
                fn = n.value.func
                fn_name = fn.id if isinstance(fn, ast.Name) else getattr(fn, "attr", "")
                if fn_name in ("NewType", "NamedTuple"):
                    defs += 1
    nbloc = sum(f.non_blank_loc for f in codebase.files if not f.is_test)
    return round(defs / (nbloc / 1000.0), 2) if nbloc else 0.0


class DataOverPrimitives(Commandment):
    number = NUMBER
    name = NAME
    RuleConfig = RuleConfig

    def evaluate(self, codebase, config: RuleConfig) -> CommandmentResult:
        slot_scores: list[float] = []
        annotated = 0
        total_surface = 0
        violations: list[dict] = []

        for f in iter_functions(codebase):
            if f.file.is_test or is_dunder(f.name) or is_private(f.name):
                continue
            if _is_property_or_setter(f.node):
                continue
            fn_scores: list[float] = []
            worst_ann, worst_score = None, 2.0
            for ann in _param_annotations(f.node):
                total_surface += 1
                if ann is None:
                    continue
                annotated += 1
                s = classify_annotation(ann)
                slot_scores.append(s)
                fn_scores.append(s)
                if s < worst_score:
                    worst_score, worst_ann = s, ann
            ret = f.node.returns
            if not _exempt_return(f.name, ret):
                total_surface += 1
                if ret is not None:
                    annotated += 1
                    s = classify_annotation(ret)
                    slot_scores.append(s)
                    fn_scores.append(s)
                    # `<=` (not `<` as in the param loop) is intentional: on a tie the
                    # return type wins, since it is the more informative signal of a
                    # primitive-leaking surface ("what does this hand back?").
                    if s <= worst_score:
                        worst_score, worst_ann = s, ret
            if fn_scores:
                fm = mean(fn_scores)
                if fm < config.violation_threshold:
                    violations.append(
                        {
                            "file": f.file.relpath,
                            "line": f.lineno,
                            "function": f.qualname or f.name,
                            "domain_score": round(fm, 2),
                            "worst_type": ast.unparse(worst_ann) if worst_ann is not None else None,
                        }
                    )

        for source, cls in iter_classes(codebase):
            if source.is_test or is_private(cls.name):
                continue
            for stmt in cls.body:
                if isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name):
                    target = stmt.target.id
                    if is_private(target) or is_dunder(target):
                        continue
                    annotated += 1
                    total_surface += 1
                    slot_scores.append(classify_annotation(stmt.annotation))

        if not slot_scores:
            return self.not_measured()

        dsr = mean(slot_scores)
        score = clamp(100.0 * dsr / config.target_ratio)
        coverage = annotated / total_surface if total_surface else 0.0
        violations.sort(key=lambda v: v["domain_score"])
        # Second pass over the codebase: density is a separate corpus-level signal.
        vocab_density = _domain_vocab_density(codebase)

        return CommandmentResult(
            number=NUMBER,
            name=NAME,
            metric=round(dsr, 3),
            score_contribution=score,
            status="measured",
            detail={
                "domain_surface_ratio": round(dsr, 3),
                "slot_count": len(slot_scores),
                "annotation_coverage": round(coverage, 3),
                "domain_vocab_density": vocab_density,
                "target_ratio": config.target_ratio,
            },
            violations=violations[:50],
        )

    def detect(self, codebase, config: RuleConfig) -> list[Violation] | None:
        found = []
        annotated = False
        for f in iter_functions(codebase):
            if f.file.is_test or is_dunder(f.name) or is_private(f.name):
                continue
            if _is_property_or_setter(f.node):
                continue
            slots = _signature_slots(f)
            annotated = annotated or bool(slots)
            if is_closure(f):
                continue
            violation = _signature_violation(f, slots, config)
            if violation is not None:
                found.append(violation)
        annotated = annotated or any(
            isinstance(statement, ast.AnnAssign)
            and isinstance(statement.target, ast.Name)
            and not is_private(statement.target.id)
            and not is_dunder(statement.target.id)
            for _source, cls in iter_classes(codebase)
            if not is_private(cls.name)
            for statement in cls.body
        )
        return sorted(found, key=lambda v: (v.file, v.line)) if annotated else None


def _signature_slots(f: FunctionInfo) -> list[ast.expr]:
    """The annotations ``evaluate`` scores for ``f``: annotated parameters,
    then the return unless it should be primitive. The return is last, so it
    wins a tie for the worst type, as in ``evaluate``."""
    slots = [annotation for annotation in _param_annotations(f.node) if annotation is not None]
    if f.node.returns is not None and not _exempt_return(f.name, f.node.returns):
        slots.append(f.node.returns)
    return slots


def _unannotated_parameters(node: ast.FunctionDef | ast.AsyncFunctionDef) -> list[str]:
    args = node.args
    named = [*args.posonlyargs, *args.args, *args.kwonlyargs]
    if named and named[0].arg in ("self", "cls"):
        named = named[1:]
    return [arg.arg for arg in named if arg.annotation is None]


def _signature_violation(f: FunctionInfo, slots: list[ast.expr], config: RuleConfig) -> Violation | None:
    line, end_line = def_span(f.node)
    untyped = _unannotated_parameters(f.node)
    if untyped:
        reason, detail = "untyped_signature", {"parameters": untyped}
    elif slots:
        scores = [classify_annotation(slot) for slot in slots]
        score = mean(scores)
        if score >= config.violation_threshold:
            return None
        # The first worst parameter, unless the return is as bad (``evaluate``).
        worst = min(range(len(scores)), key=lambda i: (scores[i], i))
        if slots[-1] is f.node.returns and scores[-1] <= scores[worst]:
            worst = len(scores) - 1
        reason = "primitive_signature"
        detail = {"domain_score": round(score, 2), "worst_type": ast.unparse(slots[worst])}
    else:
        return None
    return Violation(
        commandment=NUMBER,
        reason=reason,
        file=f.file.relpath,
        line=line,
        end_line=end_line,
        symbol=f.qualname or f.name,
        detail=detail,
        column=f.node.col_offset,
    )
