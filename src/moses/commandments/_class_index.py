"""ClassIndex — the classes of a Codebase, each under its module and name.

Rules that ask "is this base, or this annotation, one of our classes?" must
not match bare names: two unrelated classes called ``Node`` are two classes,
and ``Model`` imported from a framework is not the ``Model`` defined three
packages away. A class is keyed by ``(rooted module name, qualified name)``,
and a name in a file is resolved the way Python would: to a class defined in
that file, or through the file's imports to the module that defines it.
"""

from __future__ import annotations

import ast
from collections import Counter
from dataclasses import dataclass

from ..models import Codebase, SourceFile
from ._ast_helpers import code_index, parse_file, walk
from ._import_graph import ModuleNames

ClassKey = tuple[str, str]  # (rooted module name, qualified name)

_MODULE, _CLASS = "module", "class"


@dataclass(frozen=True)
class ClassEntry:
    """One class definition. ``nested`` marks a class defined inside another
    class or inside a function."""

    key: ClassKey
    source: SourceFile
    node: ast.ClassDef
    nested: bool


@dataclass(frozen=True)
class _Namespace:
    """What the names of one module mean."""

    classes: dict[str, ClassKey]  # qualified name -> the class defined here
    lone: dict[str, ClassKey]  # bare name -> the only class here that has it
    # local name -> (module, name inside it); the name is None when the local
    # name is the module itself (`import pkg.m as pm`)
    imports: dict[str, tuple[str, str | None]]


def _dotted(node: ast.AST) -> list[str] | None:
    """``a.b.c`` as ``["a", "b", "c"]``; ``None`` for any other expression."""
    parts: list[str] = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if not isinstance(node, ast.Name):
        return None
    parts.append(node.id)
    return parts[::-1]


def _imports(tree: ast.Module, module: str, names: ModuleNames) -> dict[str, tuple[str, str | None]]:
    """The names ``tree`` binds by importing, each with the module it comes
    from as the import spells it. A name imported twice means what the
    import nearest the top of the module says."""
    bound: dict[str, tuple[str, str | None]] = {}
    for node in walk(tree):  # breadth first: outer statements come first
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.asname:
                    bound.setdefault(alias.asname, (alias.name, None))
                else:
                    top = alias.name.partition(".")[0]
                    bound.setdefault(top, (top, None))
        elif isinstance(node, ast.ImportFrom):
            origin = names.origin(node, module)
            for alias in node.names:
                if origin and alias.name != "*":
                    bound.setdefault(alias.asname or alias.name, (origin, alias.name))
    return bound


def _base_expression(base: ast.expr) -> ast.expr:
    """``Box[int]`` inherits from ``Box``."""
    return base.value if isinstance(base, ast.Subscript) else base


def _text(expression: ast.expr) -> str:
    parts = _dotted(expression)
    if parts:
        return ".".join(parts)
    try:
        return ast.unparse(expression)
    except RecursionError:
        return "<expression>"


class ClassIndex:
    """Every class of a Codebase, and what a name in one of its files refers to."""

    def __init__(self, classes: list[ClassEntry], namespaces: dict[str, _Namespace],
                 module_of: dict[str, str], spelled: dict[str, str]) -> None:
        self.classes = classes
        self._namespaces = namespaces
        self._module_of = module_of  # relpath -> rooted module name
        self._spelled = spelled  # every spelling of a module -> its rooted name
        self._by_key: dict[ClassKey, ClassEntry] = {}
        for entry in classes:
            self._by_key.setdefault(entry.key, entry)  # a redefinition is listed, not indexed
        self._module_like = {
            ".".join(parts[: stop + 1])
            for parts in (name.split(".") for name in self._spelled)
            for stop in range(len(parts))
        }
        self._split: dict[ClassKey, tuple[list[ClassKey], list[str]]] = {}
        self._subclasses: dict[ClassKey, list[ClassKey]] = {}
        for key in self._by_key:
            for base in self.bases(key):
                self._subclasses.setdefault(base, []).append(key)

    @classmethod
    def of(cls, codebase: Codebase) -> "ClassIndex":
        """The index of ``codebase``, built once for the files it holds and
        kept on it, as ``parse_file`` keeps a tree on its SourceFile."""
        files = tuple(id(source) for source in codebase.files)
        cached = getattr(codebase, "_moses_class_index", None)
        if cached is None or cached[0] != files:
            cached = (files, cls._build(codebase))
            codebase._moses_class_index = cached  # type: ignore[attr-defined]
        return cached[1]

    @classmethod
    def _build(cls, codebase: Codebase) -> "ClassIndex":
        classes: list[ClassEntry] = []
        namespaces: dict[str, _Namespace] = {}
        module_of: dict[str, str] = {}
        spelling = ModuleNames(codebase)
        for module, source in spelling.modules.items():
            module_of[source.relpath] = module
            tree = parse_file(source)
            if tree is None:
                namespaces[module] = _Namespace({}, {}, {})
                continue
            found = sorted(
                (
                    ClassEntry((module, symbol), source, node, nested="." in symbol)
                    for symbol, node in code_index(source).symbols
                    if isinstance(node, ast.ClassDef)
                ),
                key=lambda entry: (entry.node.lineno, entry.node.col_offset),
            )
            classes.extend(found)
            defined: dict[str, ClassKey] = {}
            for entry in found:
                defined.setdefault(entry.key[1], entry.key)
            names = Counter(qualified.rpartition(".")[2] for qualified in defined)
            lone = {
                qualified.rpartition(".")[2]: key
                for qualified, key in defined.items()
                if names[qualified.rpartition(".")[2]] == 1
            }
            namespaces[module] = _Namespace(defined, lone, _imports(tree, module, spelling))
        return cls(classes, namespaces, module_of, spelling.spelled)

    def _lookup(self, module: str, name: str) -> tuple[str, object] | None:
        """What ``name`` means at the top of ``module``: a class, a module, or
        nothing this index knows. Follows a name handed on from module to
        module (``from .base import Thing`` in a package's ``__init__``)."""
        seen: set[tuple[str, str]] = set()
        while (module, name) not in seen:
            seen.add((module, name))
            namespace = self._namespaces.get(self._spelled.get(module, module))
            if namespace is None:
                return None
            if name in namespace.classes:
                return _CLASS, namespace.classes[name]
            bound = namespace.imports.get(name)
            if bound is None:
                return None
            origin, inner = bound
            if inner is None:
                return _MODULE, origin
            if f"{origin}.{inner}" in self._module_like:
                return _MODULE, f"{origin}.{inner}"
            module, name = origin, inner
        return None  # imports that chase each other

    def _member(self, owner: tuple[str, object] | None, name: str) -> tuple[str, object] | None:
        if owner is None:
            return None
        kind, value = owner
        if kind == _MODULE:
            if f"{value}.{name}" in self._module_like:
                return _MODULE, f"{value}.{name}"
            return self._lookup(value, name)
        nested = (value[0], f"{value[1]}.{name}")
        return (_CLASS, nested) if nested in self._by_key else None

    def resolve(self, node: ast.AST, source: SourceFile) -> ClassKey | None:
        """The class of the Codebase that a ``Name`` or dotted ``Attribute``
        in ``source`` refers to: one defined in that file, or reached through
        its imports. ``None`` for anything else. A nested class is also found
        by its bare name inside its own file, while only one class has it."""
        parts = _dotted(node)
        module = self._module_of.get(source.relpath)
        if parts is None or module is None:
            return None
        found = self._lookup(module, parts[0])
        if found is None and len(parts) == 1:
            return self._namespaces[module].lone.get(parts[0])
        for name in parts[1:]:
            found = self._member(found, name)
        return found[1] if found is not None and found[0] == _CLASS else None

    def defined(self, source: SourceFile, qualified: str) -> ClassKey | None:
        """The class ``source`` defines under the qualified name ``qualified``."""
        key = (self._module_of.get(source.relpath, ""), qualified)
        return key if key in self._by_key else None

    def resolve_annotation(self, annotation: ast.expr | None, source: SourceFile) -> list[ClassKey]:
        """The classes of the Codebase an annotation asks for: the class it
        names, also inside ``X | None``, ``Optional[X]``, ``Union[X, Y]`` and
        quotes. A collection of ``X`` does not ask for an ``X``."""
        found: list[ClassKey] = []
        pending = [annotation] if annotation is not None else []
        while pending:
            node = pending.pop(0)
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                try:
                    pending.append(ast.parse(node.value, mode="eval").body)
                except (SyntaxError, ValueError, RecursionError):
                    pass  # not an expression: it names nothing
            elif isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr):
                pending += [node.left, node.right]
            elif isinstance(node, ast.Subscript):
                wrapper = (_dotted(node.value) or [""])[-1]
                if wrapper in ("Optional", "Union"):
                    inner = node.slice
                    pending += inner.elts if isinstance(inner, ast.Tuple) else [inner]
            else:
                resolved = self.resolve(node, source)
                if resolved is not None and resolved not in found:
                    found.append(resolved)
        return found

    def _split_bases(self, key: ClassKey) -> tuple[list[ClassKey], list[str]]:
        if key not in self._split:
            self._split[key] = self._resolve_bases(key)
        return self._split[key]

    def _resolve_bases(self, key: ClassKey) -> tuple[list[ClassKey], list[str]]:
        entry = self._by_key.get(key)
        inside: list[ClassKey] = []
        outside: list[str] = []
        for base in entry.node.bases if entry else ():
            expression = _base_expression(base)
            resolved = self.resolve(expression, entry.source)
            if resolved is None:
                outside.append(_text(expression))
            elif resolved not in inside and resolved != key:
                inside.append(resolved)
        return inside, outside

    def get(self, key: ClassKey) -> ClassEntry | None:
        return self._by_key.get(key)

    def bases(self, key: ClassKey) -> list[ClassKey]:
        """The bases of ``key`` that are classes of the Codebase."""
        return list(self._split_bases(key)[0])

    def external_bases(self, key: ClassKey) -> list[str]:
        """The bases of ``key`` from outside the Codebase, as written."""
        return list(self._split_bases(key)[1])

    def ancestors(self, key: ClassKey) -> list[ClassKey]:
        """Every class of the Codebase above ``key``, nearest first."""
        found: list[ClassKey] = []
        level = self.bases(key)
        while level:
            fresh = [base for base in level if base not in found and base != key]
            found.extend(dict.fromkeys(fresh))
            level = [above for base in fresh for above in self.bases(base)]
        return found

    def overrides(self, source: SourceFile, qualname: str) -> bool:
        """Whether the method ``qualname`` of ``source`` redefines a method
        that a class of the Codebase above its own class defines: its
        signature was chosen there."""
        owner, _, name = qualname.rpartition(".")
        key = self.defined(source, owner) if owner else None
        if key is None:
            return False
        return any(
            isinstance(member, (ast.FunctionDef, ast.AsyncFunctionDef)) and member.name == name
            for above in self.ancestors(key)
            if (entry := self.get(above)) is not None
            for member in entry.node.body
        )

    def subclasses(self, key: ClassKey) -> list[ClassKey]:
        """The classes of the Codebase that name ``key`` as a base."""
        return list(self._subclasses.get(key, ()))
