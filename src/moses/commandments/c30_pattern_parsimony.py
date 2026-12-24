"""Commandment 30 — Pattern parsimony.

Over-engineering: abstraction machinery a Codebase does not need. Flags the
class, with the whole class as its Span and its qualified name as the
symbol:

- ``tiny_class`` (detail ``methods``): a TinyClass, a function in disguise,
  the shape of "stop writing classes". The class has an ``__init__`` that
  only stores arguments on ``self`` (each statement a plain ``self.x =
  <expression of the parameters>``, no call), no other dunder, one named
  method (up to ``tiny_method_max``) that assigns nothing on ``self``, so
  nothing changes after construction: ``Greeter(name).greet(other)`` is
  ``greet(name, other)``. It stands alone, nothing in the Codebase inherits
  from it, and no parameter is annotated with it. A forwarder is not a named
  method: one that only hands its arguments to another method of the class
  on ``self`` (#3's pass-through, ``return self.greet(other)``) adds no
  behaviour, so counting it would let it hide the TinyClass, and deleting it
  would surface the TinyClass as new.
- ``lone_abstraction`` (detail ``subclasses``): a LoneAbstraction, an
  abstraction (ABC / ``@abstractmethod`` class) with at most one direct
  subclass in the Codebase that no parameter asks for.

``tiny_class`` is narrow on purpose. Counting every class with one
non-dunder method flagged 890 classes of django; what the samples showed,
and what is therefore left alone:

- a class with a base (780 of the 890). The method count of a subclass says
  nothing about its size: it is a framework hook, a Strategy, one variant
  among many (``class TruncMonth(TruncBase): kind = "month"``);
- a class with no named method (60), or with a dunder besides ``__init__``:
  a value with ``__eq__``, a sentinel, a descriptor, a callable, an
  iterator, a proxy. Its dunders are what it is for;
- a class other classes inherit from, and one that leaves a method to its
  subclasses (``raise NotImplementedError``): a mixin or a base, not a
  function;
- a class whose constructor builds something (a compiled pattern, a
  connection), checks its arguments, or is missing; a class whose method
  keeps state (a counter, a cache); a class some signature asks for (a type
  in use). Before these, the samples held 2 or 3 functions in disguise of 8.

A class is the one its module and name say it is (``ClassIndex``), and
subclasses are counted by it. Nested classes are not judged (``Meta``,
``Config``), nor are data types (TinyTypes, which #27 rewards). ``None`` when
no class is judged.
"""

from __future__ import annotations

import ast
from dataclasses import dataclass

from ..models import Violation
from ._ast_helpers import (
    forwarded_call,
    is_abstraction,
    is_data_type,
    is_dunder,
    is_string_statement,
    iter_functions,
    leaves_methods_to_subclasses,
    methods_of,
    stands_alone,
    walk,
)
from ._class_index import ClassIndex, ClassKey
from .base import Commandment

NUMBER = 30
NAME = "Pattern parsimony"


@dataclass(frozen=True)
class RuleConfig:
    tiny_method_max: int = 1


def _is_forwarder(method, siblings: set[str]) -> bool:
    """Whether ``method`` only forwards its arguments to another method of
    its class, called on its first parameter (#3's pass-through):
    ``return self.greet(other)``. Decorators are not read, so the first
    parameter is the instance for an ordinary method and ``cls`` for a
    ``classmethod``."""
    call = forwarded_call(method)
    positional = [*method.args.posonlyargs, *method.args.args]
    if call is None or not positional or not isinstance(call.func.value, ast.Name):
        return False
    target = call.func.attr
    return call.func.value.id == positional[0].arg and target in siblings and target != method.name


def _named_methods(cls: ast.ClassDef) -> list:
    """The methods that give ``cls`` its behaviour: not dunders, and not
    forwarders to another of its methods."""
    methods = methods_of(cls)
    siblings = {method.name for method in methods}
    return [method for method in methods if not is_dunder(method.name) and not _is_forwarder(method, siblings)]


def _asked_for(index: ClassIndex, codebase) -> set[ClassKey]:
    """The classes some parameter of the Codebase is annotated with."""
    asked: set[ClassKey] = set()
    for f in iter_functions(codebase):
        args = f.node.args
        for arg in [*args.posonlyargs, *args.args, *args.kwonlyargs]:
            asked.update(index.resolve_annotation(arg.annotation, f.file))
    return asked


_SIMPLE = (
    ast.Name, ast.Constant, ast.Attribute, ast.Subscript, ast.Slice, ast.BoolOp, ast.BinOp,
    ast.UnaryOp, ast.Compare, ast.IfExp, ast.Tuple, ast.List, ast.Set, ast.Dict, ast.Starred,
    ast.expr_context, ast.boolop, ast.operator, ast.unaryop, ast.cmpop,
)


def _instance_root(target: ast.AST, instance: str) -> bool:
    """Whether ``target`` is ``self.x``, ``self.x[k]``, ``self.x.y``…"""
    while isinstance(target, (ast.Attribute, ast.Subscript)):
        target = target.value
        if isinstance(target, ast.Name):
            return target.id == instance
    return False


def _only_stores_arguments(init: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    """Whether the body of ``init`` is plain ``self.x = <expression of the
    parameters>`` statements, storing at least one parameter."""
    every = [*init.args.posonlyargs, *init.args.args, *init.args.kwonlyargs, init.args.vararg, init.args.kwarg]
    parameters = [arg.arg for arg in every if arg is not None]
    if not parameters:
        return False
    instance, parameters = parameters[0], set(parameters[1:])
    stored = False
    for statement in init.body:
        if is_string_statement(statement):
            continue
        if isinstance(statement, ast.Assign):
            targets, value = statement.targets, statement.value
        elif isinstance(statement, ast.AnnAssign) and statement.value is not None:
            targets, value = [statement.target], statement.value
        else:
            return False
        if not all(isinstance(t, ast.Attribute) and _instance_root(t, instance) for t in targets):
            return False
        nodes = list(walk(value))
        if not all(isinstance(node, _SIMPLE) for node in nodes):
            return False
        names = {node.id for node in nodes if isinstance(node, ast.Name)}
        if not names <= parameters:
            return False
        stored = stored or bool(names)
    return stored


def _changes_instance(method: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    """Whether ``method`` assigns, augments or deletes anything on ``self``."""
    if not method.args.args:
        return False
    instance = method.args.args[0].arg
    for node in walk(method):
        if isinstance(node, ast.Assign):
            targets = node.targets
        elif isinstance(node, (ast.AugAssign, ast.AnnAssign)):
            targets = [node.target]
        elif isinstance(node, ast.Delete):
            targets = node.targets
        else:
            continue
        for target in targets:
            parts = target.elts if isinstance(target, (ast.Tuple, ast.List)) else [target]
            if any(_instance_root(part, instance) for part in parts):
                return True
    return False


def _is_function_in_disguise(index: ClassIndex, entry, asked_for: set[ClassKey], config: RuleConfig) -> bool:
    """A constructor that stores its arguments, no other dunder, and one named
    method (up to ``tiny_method_max``) that changes nothing on the instance,
    on a class that stands alone, that nothing builds on and that no
    signature asks for."""
    cls = entry.node
    if not stands_alone(cls) or leaves_methods_to_subclasses(cls) or index.subclasses(entry.key):
        return False
    if entry.key in asked_for:
        return False
    methods = methods_of(cls)
    dunders = [method for method in methods if is_dunder(method.name)]
    named = _named_methods(cls)
    if [method.name for method in dunders] != ["__init__"] or not 1 <= len(named) <= config.tiny_method_max:
        return False
    return _only_stores_arguments(dunders[0]) and not any(_changes_instance(method) for method in named)


class PatternParsimony(Commandment):
    number = NUMBER
    name = NAME
    RuleConfig = RuleConfig

    def detect(self, codebase, config: RuleConfig) -> list[Violation] | None:
        index = ClassIndex.of(codebase)
        asked_for = _asked_for(index, codebase)
        found = []
        judged = False

        def flag(entry, reason: str, **detail) -> None:
            found.append(
                Violation(
                    commandment=NUMBER,
                    reason=reason,
                    file=entry.source.relpath,
                    line=entry.node.lineno,
                    end_line=entry.node.end_lineno or entry.node.lineno,
                    symbol=entry.key[1],
                    detail=detail,
                )
            )

        for entry in index.classes:
            if entry.nested or is_data_type(entry.node):
                continue
            judged = True
            if is_abstraction(entry.node):
                subclasses = len(index.subclasses(entry.key))
                if subclasses <= 1 and entry.key not in asked_for:
                    flag(entry, "lone_abstraction", subclasses=subclasses)
                continue
            if _is_function_in_disguise(index, entry, asked_for, config):
                flag(entry, "tiny_class", methods=len(_named_methods(entry.node)))
        return sorted(found, key=lambda v: (v.file, v.line)) if judged else None
