"""Commandment 27 — Data over primitives.

``classify_annotation`` places an annotation on a domain-richness scale: a
Concept (class/NewType/Enum/dataclass/value type) = 1.0, a weak type
(Literal) = 0.5, a Primitive (str/int/.../Any/bare container) = 0.0.
Containers score by their type arguments: list[X] -> score(X); dict[K, V] ->
min(score(K), score(V)); Optional[X] -> score(X).

The rule flags the signature of each public function of a non-test file (not
private, not a dunder, not a property getter, setter or deleter), closures
aside (only the function around one calls it):

- ``untyped_signature``: a parameter has no annotation (``self``/``cls``,
  ``*args`` and ``**kwargs`` aside), detail ``parameters``;
- ``primitive_signature``: primitive obsession. Every parameter is annotated
  and more than ``primitive_budget`` of them (three or more at the default,
  ``self``/``cls``, ``*args`` and ``**kwargs`` aside) are annotated with
  Primitives, scored 0 on the scale above (``str``, ``list[int]``,
  ``Optional[float]``); detail ``parameters``, the names of those. A
  Primitive or two is how most functions take a name, a count or a flag, and
  the return is not counted: what a function hands back is not what its
  caller has to build.

The Span is the ``def`` statement (with its column): the function is not
long or tangled because of what its parameters are called. The symbol is
the function. A Codebase with nothing annotated is judged, and its untyped
signatures flagged: skipping it would reward deleting annotations. ``None``
only when the Codebase has no such public function.
"""

from __future__ import annotations

import ast
from dataclasses import dataclass

from ..models import Violation
from ._ast_helpers import FunctionInfo, def_span, is_closure, is_dunder, is_private, iter_functions
from .base import Commandment

NUMBER = 27
NAME = "Data over primitives"


@dataclass(frozen=True)
class RuleConfig:
    # A signature is primitive when more than this many of its
    # parameters are annotated with Primitives.
    # Budget from the 80-repository Benchmark (2026-12-11): statement-weighted
    # 80th percentile of the pooled units, 2 (p70 1, p90 3).
    primitive_budget: int = 2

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


def _is_property_or_setter(node: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    for dec in node.decorator_list:
        if isinstance(dec, ast.Name) and dec.id == "property":
            return True
        if isinstance(dec, ast.Attribute) and dec.attr in ("setter", "getter", "deleter"):
            return True
    return False


class DataOverPrimitives(Commandment):
    number = NUMBER
    name = NAME
    RuleConfig = RuleConfig

    def detect(self, codebase, config: RuleConfig) -> list[Violation] | None:
        found = []
        judged = False
        for f in iter_functions(codebase):
            if f.file.is_test or is_dunder(f.name) or is_private(f.name):
                continue
            if _is_property_or_setter(f.node) or is_closure(f):
                continue
            judged = True
            violation = _signature_violation(f, config)
            if violation is not None:
                found.append(violation)
        return sorted(found, key=lambda v: (v.file, v.line)) if judged else None


def _named_parameters(node: ast.FunctionDef | ast.AsyncFunctionDef) -> list[ast.arg]:
    """The parameters a caller fills in by position or name: ``self``/``cls``,
    ``*args`` and ``**kwargs`` aside."""
    args = node.args
    named = [*args.posonlyargs, *args.args, *args.kwonlyargs]
    if named and named[0].arg in ("self", "cls"):
        named = named[1:]
    return named


def _signature_violation(f: FunctionInfo, config: RuleConfig) -> Violation | None:
    line, end_line = def_span(f.node)
    parameters = _named_parameters(f.node)
    untyped = [arg.arg for arg in parameters if arg.annotation is None]
    primitive = [
        arg.arg
        for arg in parameters
        if arg.annotation is not None and classify_annotation(arg.annotation) == 0.0
    ]
    if untyped:
        reason = "untyped_signature"
        detail = {"parameters": untyped}
    elif len(primitive) > config.primitive_budget:
        reason = "primitive_signature"
        detail = {"parameters": primitive}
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
