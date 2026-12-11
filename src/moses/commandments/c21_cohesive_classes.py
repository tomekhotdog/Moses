"""Commandment 21 — Cohesive classes (LCOM4).

Build an undirected graph over a class's methods: edge if two methods share an
instance attribute or one calls the other. LCOM4 = number of connected
components. Mean across classes. Curve: 100 − 50·max(0, M − 1).

Score v3 (``detect``) flags the class instead of averaging: ``low_cohesion``
when its methods fall into more than one component, with the class as its
Span and the number as ``components``. LCOM4 read off the text is wrong more
often than right (82 of django's 188 root classes had more than one
component), so ``detect`` judges only what the text can show:

- the graph is over instance methods, properties included. Dunders, static
  methods, class methods and stubs (a body of ``pass``, ``...``, a docstring
  or a ``raise``) are left out, and so is a method that never mentions
  ``self``: a hook returning a constant is a static method in all but name;
- a plain accessor (``return self._x``, ``self._x = value``) is the attribute
  it stands for, not a method;
- two methods are tied when they name the same attribute (``self.x``,
  ``getattr(self, "x")``), or when one names the other in any way: a call, a
  property read, the bound method handed on as a callback (``evaluate``
  follows calls only);
- a method that uses ``self`` whole (handed to a call, returned, subscripted,
  iterated, an attribute by computed name) is tied to every other: what it
  reaches cannot be seen;
- a class needs two methods in the graph to be judged, and is not judged when
  it is nested, a data type, an abstraction or a Protocol, when a method of
  it is left to subclasses (``raise NotImplementedError``), or when it has a
  base other than ``object`` or ``Generic[...]``: what it inherits, or what a
  subclass brings, is invisible here.

Still flagged, and arguable: a helper reached only from ``__init__`` or
another dunder, and a record whose mutators each keep their own list
(``add_child``, ``add_parent``).

``None`` when no class is judged.
"""

from __future__ import annotations

import ast
from dataclasses import dataclass

from ..models import CommandmentResult, Violation
from ._ast_helpers import (
    FunctionNode,
    clamp,
    decorator_names,
    is_abstraction,
    is_data_type,
    is_dunder,
    is_string_statement,
    iter_classes,
    mean,
    methods_of,
    parse_file,
    walk_with_symbol,
)
from .base import Commandment

NUMBER = 21
NAME = "Cohesive classes"


@dataclass(frozen=True)
class RuleConfig:
    budget: float = 1.0
    slope: float = 50.0


def _self_attrs(method) -> set[str]:
    attrs: set[str] = set()
    self_name = method.args.args[0].arg if method.args.args else None
    if self_name is None:
        return attrs
    for node in ast.walk(method):
        if (
            isinstance(node, ast.Attribute)
            and isinstance(node.value, ast.Name)
            and node.value.id == self_name
        ):
            attrs.add(node.attr)
    return attrs


def _calls_to_self_methods(method) -> set[str]:
    calls: set[str] = set()
    self_name = method.args.args[0].arg if method.args.args else None
    if self_name is None:
        return calls
    for node in ast.walk(method):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and isinstance(node.func.value, ast.Name)
            and node.func.value.id == self_name
        ):
            calls.add(node.func.attr)
    return calls


def lcom4(cls: ast.ClassDef) -> int:
    methods = [m for m in methods_of(cls) if not is_dunder(m.name)]
    names = [m.name for m in methods]
    if len(methods) <= 1:
        return 1 if methods else 0

    attrs = {m.name: _self_attrs(m) for m in methods}
    calls = {m.name: _calls_to_self_methods(m) for m in methods}
    name_set = set(names)

    parent = {n: n for n in names}

    def find(x: str) -> str:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a: str, b: str) -> None:
        parent[find(a)] = find(b)

    for i, a in enumerate(names):
        for b in names[i + 1 :]:
            shares_attr = bool(attrs[a] & attrs[b])
            calls_each = (b in calls[a]) or (a in calls[b])
            if shares_attr or calls_each:
                union(a, b)
        # method that calls another self method links them.
        for callee in calls[a] & name_set:
            union(a, callee)

    components = {find(n) for n in names}
    return len(components)


_OWN_ROOTS = frozenset({"object", "Generic"})


def _stands_alone(cls: ast.ClassDef) -> bool:
    """No base whose state and methods would be invisible in this class."""
    for base in cls.bases:
        target = base.value if isinstance(base, ast.Subscript) else base
        name = target.id if isinstance(target, ast.Name) else getattr(target, "attr", None)
        if name not in _OWN_ROOTS:
            return False
    return True


def _is_stub(method: FunctionNode) -> bool:
    """A body that does nothing: ``pass``, ``...``, a docstring, a ``raise``."""
    return all(
        isinstance(statement, (ast.Pass, ast.Raise))
        or is_string_statement(statement)
        or (isinstance(statement, ast.Expr) and isinstance(statement.value, ast.Constant))
        for statement in method.body
    )


def _leaves_it_to_subclasses(method: FunctionNode) -> bool:
    """``raise NotImplementedError``: how a base class marks a method abstract
    without ``abc``."""
    body = [statement for statement in method.body if not is_string_statement(statement)]
    if len(body) != 1 or not isinstance(body[0], ast.Raise):
        return False
    raised = body[0].exc
    raised = raised.func if isinstance(raised, ast.Call) else raised
    return isinstance(raised, ast.Name) and raised.id == "NotImplementedError"


def _instance_methods(cls: ast.ClassDef) -> list[FunctionNode]:
    """The methods that can hold a share of the instance's state."""
    return [
        method
        for method in methods_of(cls)
        if not is_dunder(method.name)
        and not {"staticmethod", "classmethod"} & set(decorator_names(method))
        and method.args.args
        and not _is_stub(method)
    ]


def _attribute_of(node: ast.AST, instance: str) -> str | None:
    """``x`` when ``node`` is ``self.x``."""
    if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
        return node.attr if node.value.id == instance else None
    return None


def _accessed(method: FunctionNode) -> str | None:
    """The attribute a plain accessor stands for: its body is ``return
    self.x``, or ``self.x = value``. ``None`` for any other method."""
    body = [statement for statement in method.body if not is_string_statement(statement)]
    if len(body) != 1:
        return None
    (only,) = body
    instance = method.args.args[0].arg
    if isinstance(only, ast.Return):
        return _attribute_of(only.value, instance)
    if isinstance(only, ast.Assign) and len(only.targets) == 1 and isinstance(only.value, ast.Name):
        return _attribute_of(only.targets[0], instance)
    return None


_BY_NAME = frozenset({"getattr", "hasattr", "setattr", "delattr"})


def _instance_uses(method: FunctionNode) -> tuple[set[str], bool] | None:
    """How ``method`` uses its instance: the attributes it names (``self.x``,
    ``getattr(self, "x")``), and whether it also uses ``self`` whole (handed
    to a call, returned, subscripted, iterated, an attribute by computed
    name), where what it reaches cannot be seen. ``None`` when it never
    mentions ``self``: a static method in all but name."""
    instance = method.args.args[0].arg
    names: set[str] = set()
    named: set[int] = set()  # the mentions of self that name an attribute
    mentions: list[int] = []
    for node in ast.walk(method):
        if isinstance(node, ast.Name) and node.id == instance:
            mentions.append(id(node))
        elif _attribute_of(node, instance) is not None:
            names.add(node.attr)
            named.add(id(node.value))
        elif (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id in _BY_NAME
            and len(node.args) >= 2
            and isinstance(node.args[0], ast.Name)
            and node.args[0].id == instance
            and isinstance(node.args[1], ast.Constant)
            and isinstance(node.args[1].value, str)
        ):
            names.add(node.args[1].value)
            named.add(id(node.args[0]))
    if not mentions:
        return None
    return names, any(mention not in named for mention in mentions)


def _components(methods: list[FunctionNode]) -> int | None:
    """Connected components among ``methods``: two are tied when they name the
    same attribute of the instance, or one names the other. A plain accessor
    is the attribute it returns, not a method; a method that never mentions
    the instance is left out; one that uses the instance whole is tied to
    every other. ``None`` when fewer than two methods are left to compare."""
    stands_for: dict[str, set[str | None]] = {}
    for method in methods:  # a getter and its setter share a name
        stands_for.setdefault(method.name, set()).add(_accessed(method))
    alias = {
        name: next(iter(attributes))
        for name, attributes in stands_for.items()
        if len(attributes) == 1 and None not in attributes
    }
    uses: dict[str, set[str]] = {}
    whole = False
    for method in methods:
        used = None if method.name in alias else _instance_uses(method)
        if used is None:
            continue
        names, opaque = used
        whole = whole or opaque
        uses.setdefault(method.name, set()).update(alias.get(name, name) for name in names)
    if len(uses) < 2:
        return None
    if whole:
        return 1

    parent = {name: name for name in uses}

    def find(name: str) -> str:
        while parent[name] != name:
            parent[name] = parent[parent[name]]
            name = parent[name]
        return name

    first_user: dict[str, str] = {}
    for method, names in uses.items():
        for name in names:
            if name in parent:
                parent[find(method)] = find(name)
            parent[find(method)] = find(first_user.setdefault(name, method))
    return len({find(name) for name in parent})


def _is_judged(symbol: str, cls: ast.ClassDef) -> bool:
    """Whether the cohesion of ``cls`` can be read from its own text."""
    if "." in symbol or is_data_type(cls) or is_abstraction(cls) or not _stands_alone(cls):
        return False
    return not any(_leaves_it_to_subclasses(method) for method in methods_of(cls))


class CohesiveClasses(Commandment):
    number = NUMBER
    name = NAME
    RuleConfig = RuleConfig

    def evaluate(self, codebase, config: RuleConfig) -> CommandmentResult:
        values = []
        violations = []
        for source, cls in iter_classes(codebase):
            score = lcom4(cls)
            if score == 0:
                continue
            values.append(score)
            if score > 1:
                violations.append(
                    {
                        "file": source.relpath,
                        "line": cls.lineno,
                        "function": cls.name,
                        "lcom4": score,
                    }
                )

        if not values:
            return self.not_measured()

        m = mean(values)
        score = clamp(100 - config.slope * max(0, m - config.budget))
        violations.sort(key=lambda v: v["lcom4"], reverse=True)

        return CommandmentResult(
            number=NUMBER,
            name=NAME,
            metric=round(m, 2),
            score_contribution=score,
            status="measured",
            detail={"mean_lcom4": round(m, 2), "class_count": len(values)},
            violations=violations[:50],
        )

    def detect(self, codebase, config: RuleConfig) -> list[Violation] | None:
        found = []
        judged = False
        for source in codebase.files:
            tree = parse_file(source)
            if tree is None:
                continue
            for symbol, node in walk_with_symbol(tree):
                if not isinstance(node, ast.ClassDef) or not _is_judged(symbol, node):
                    continue
                components = _components(_instance_methods(node))
                if components is None:
                    continue
                judged = True
                if components > 1:
                    found.append(
                        Violation(
                            commandment=NUMBER,
                            reason="low_cohesion",
                            file=source.relpath,
                            line=node.lineno,
                            end_line=node.end_lineno or node.lineno,
                            symbol=symbol,
                            detail={"components": components},
                        )
                    )
        return sorted(found, key=lambda v: (v.file, v.line)) if judged else None
