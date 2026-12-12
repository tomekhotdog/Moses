"""Commandment 21 — Cohesive classes (LCOM4).

Builds an undirected graph over a class's methods, an edge where two methods
share an instance attribute or one names the other; LCOM4 is the number of
connected components. Flags the class, reason ``low_cohesion``, when its
methods fall into more than one component; the Span is the whole class, the
symbol its name, the detail ``components``. Plain LCOM4 read off the text is
wrong more often than right (82 of django's 188 root classes had more than
one component), so the rule judges only what the text can show:

- the graph is over instance methods, properties included. Dunders, static
  methods, class methods and stubs (a body of ``pass``, ``...``, a docstring
  or a ``raise``) are left out, and so is a method that never mentions
  ``self``: a hook returning a constant is a static method in all but name;
- a plain accessor (``return self._x``, ``self._x = value``) is the attribute
  it stands for, not a method;
- two methods are tied when they name the same attribute (``self.x``,
  ``getattr(self, "x")``), or when one names the other in any way: a call, a
  property read, the bound method handed on as a callback;
- attributes that ``__init__`` derives from one argument, or from one
  another, are one piece of state: with ``self._rows = rows`` and
  ``self.height = len(rows)``, a method reading the rows and one reading the
  height are about the same thing. LCOM4 leaves the constructor out
  altogether, which called such a class two. Derived means the argument
  itself or a call over it; taking an attribute of it is not
  (``self.db = cfg.db`` and ``self.mail = cfg.mail`` are two things the
  configuration carries);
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

The rule judges few classes of framework code: it skips any class with a
base other than ``object`` or ``Generic[...]``: 1,581 of django's 1,907
top-level classes (83%).

``None`` when no class is judged.
"""

from __future__ import annotations

import ast
from dataclasses import dataclass

from ..models import Violation
from ._ast_helpers import (
    FunctionNode,
    decorator_names,
    is_abstraction,
    is_data_type,
    is_dunder,
    is_string_statement,
    leaves_methods_to_subclasses,
    methods_of,
    own_nodes,
    parse_file,
    stands_alone,
    walk_with_symbol,
)
from .base import Commandment

NUMBER = 21
NAME = "Cohesive classes"


@dataclass(frozen=True)
class RuleConfig:
    pass


def _is_stub(method: FunctionNode) -> bool:
    """A body that does nothing: ``pass``, ``...``, a docstring, a ``raise``."""
    return all(
        isinstance(statement, (ast.Pass, ast.Raise))
        or is_string_statement(statement)
        or (isinstance(statement, ast.Expr) and isinstance(statement.value, ast.Constant))
        for statement in method.body
    )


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


def _assigned(node: ast.AST) -> tuple[list[ast.expr], ast.expr] | None:
    """(targets, value) of an assignment statement."""
    if isinstance(node, ast.Assign):
        return node.targets, node.value
    if isinstance(node, (ast.AnnAssign, ast.AugAssign)) and node.value is not None:
        return [node.target], node.value
    return None


def _derived_from(value: ast.expr) -> list[ast.AST]:
    """The nodes of ``value`` it is derived from whole: all of them but an
    object whose attribute is merely taken (``cfg`` in ``cfg.db``). A call
    over it (``len(rows)``, ``text.lower()``) derives from it."""
    nodes = list(ast.walk(value))
    called = {id(node.func) for node in nodes if isinstance(node, ast.Call)}
    parted = {
        id(node.value) for node in nodes if isinstance(node, ast.Attribute) and id(node) not in called
    }
    return [node for node in nodes if id(node) not in parted]


def _constructed_together(cls: ast.ClassDef) -> dict[str, object]:
    """For each attribute ``__init__`` sets, a token shared by the attributes
    it derives from the same argument, or from one another: ``self._rows =
    rows`` and ``self.height = len(rows)`` are one piece of state. Attributes
    built from different arguments, or from nothing, each keep their own, and
    so do attributes that take different attributes of one argument
    (``self.db = cfg.db``, ``self.mail = cfg.mail``)."""
    init = next((m for m in methods_of(cls) if m.name == "__init__" and m.args.args), None)
    if init is None:
        return {}
    instance = init.args.args[0].arg
    assignments = [found for node in own_nodes(init) if (found := _assigned(node))]
    local = {arg.arg for arg in ast.walk(init.args) if isinstance(arg, ast.arg)} - {instance}
    local |= {
        target.id
        for targets, _value in assignments
        for target in targets
        if isinstance(target, ast.Name)
    }
    parent: dict[tuple[str, str], tuple[str, str]] = {}

    def find(token: tuple[str, str]) -> tuple[str, str]:
        parent.setdefault(token, token)
        while parent[token] != token:
            parent[token] = parent[parent[token]]
            token = parent[token]
        return token

    def token_of(node: ast.AST) -> tuple[str, str] | None:
        if isinstance(node, ast.Name):
            return ("local", node.id) if node.id in local else None
        attribute = _attribute_of(node, instance)
        return ("attribute", attribute) if attribute is not None else None

    for targets, value in assignments:
        sources = {token for inner in _derived_from(value) if (token := token_of(inner))}
        for target in targets:
            for part in target.elts if isinstance(target, ast.Tuple) else [target]:
                made = token_of(part)
                for source in sources if made else ():
                    parent[find(made)] = find(source)
    return {name: find((kind, name)) for kind, name in list(parent) if kind == "attribute"}


def _components(cls: ast.ClassDef) -> int | None:
    """Connected components among the instance methods of ``cls``: two are
    tied when they name the same attribute of the instance (or two that the
    constructor derives from one argument), or one names the other. A plain
    accessor is the attribute it returns, not a method; a method that never
    mentions the instance is left out; one that uses the instance whole is
    tied to every other. ``None`` when fewer than two methods are left to
    compare."""
    methods = _instance_methods(cls)
    state = _constructed_together(cls)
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

    first_user: dict[object, str] = {}
    for method, names in uses.items():
        for name in names:
            if name in parent:
                parent[find(method)] = find(name)
            parent[find(method)] = find(first_user.setdefault(state.get(name, name), method))
    return len({find(name) for name in parent})


def _is_judged(symbol: str, cls: ast.ClassDef) -> bool:
    """Whether the cohesion of ``cls`` can be read from its own text."""
    if "." in symbol or is_data_type(cls) or is_abstraction(cls) or not stands_alone(cls):
        return False
    return not leaves_methods_to_subclasses(cls)


class CohesiveClasses(Commandment):
    number = NUMBER
    name = NAME
    RuleConfig = RuleConfig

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
                components = _components(node)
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
