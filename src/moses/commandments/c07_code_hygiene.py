"""Commandment 7 — Code hygiene.

Housekeeping violations per kLOC across non-test files only. Five detectors,
each tagging its violations with a reason:

- ``missing_docstring``: module-level public function/class without a docstring
  (methods are out of scope). Two principled exemptions: private modules
  (basename starting with "_") are not public API, and TinyType-family classes
  (dataclass / Enum / NamedTuple / Protocol / Exception subclasses) are data,
  not API surface demanding prose.
- ``resource_unsafe``: ``open(...)`` call not used as a ``with`` context manager.
- ``import_side_effect``: module-level statement that runs work at import time
  (anything beyond imports, defs, assignments, asserts, docstrings, the
  ``__name__``/``TYPE_CHECKING`` guards, and try-import blocks).
- ``unused_import``: imported name never referenced (skipped for
  ``__init__.py``, star-import files, and ``__future__`` compiler directives).
- ``dangerous_construct``: ``eval``/``exec``, ``shell=True``, or a mutable
  default argument.

Curve: 100 - slope * violations_per_kloc.
"""

from __future__ import annotations

import ast
import re
from dataclasses import dataclass

from ..models import CommandmentResult, Violation
from ._ast_helpers import clamp, is_data_type, is_dunder, is_private, parse_file, symbol_at
from .base import Commandment

NUMBER = 7
NAME = "Code hygiene"


@dataclass(frozen=True)
class RuleConfig:
    slope: float = 8.0


def _missing_docstrings(tree: ast.Module, relpath: str) -> list[tuple[int, str]]:
    if relpath.rsplit("/", 1)[-1].startswith("_"):
        return []  # private modules are not public API
    out = []
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            if is_private(node.name) or is_dunder(node.name):
                continue
            if isinstance(node, ast.ClassDef) and is_data_type(node):
                continue
            if ast.get_docstring(node) is None:
                out.append((node.lineno, node.name))
    return out


def _unsafe_opens(tree: ast.Module) -> list[tuple[int, str]]:
    """``open()`` calls and ``.acquire()`` lock calls outside a ``with``.

    Scope note: method-form ``obj.open()`` is deliberately NOT flagged (it is
    not the builtin), and only the literal ``acquire`` attribute is matched.
    """
    safe_ids = {
        id(item.context_expr)
        for node in ast.walk(tree)
        if isinstance(node, (ast.With, ast.AsyncWith))
        for item in node.items
    }
    hits = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or id(node) in safe_ids:
            continue
        if isinstance(node.func, ast.Name) and node.func.id == "open":
            hits.append((node.lineno, "open"))
        elif isinstance(node.func, ast.Attribute) and node.func.attr == "acquire":
            hits.append((node.lineno, "acquire"))
    return hits


_ALLOWED_TOPLEVEL = (
    ast.Import,
    ast.ImportFrom,
    ast.FunctionDef,
    ast.AsyncFunctionDef,
    ast.ClassDef,
    ast.Assign,
    ast.AnnAssign,
    ast.AugAssign,
    ast.Assert,
    ast.Pass,
)


def _import_time_statements(tree: ast.Module) -> list[ast.stmt]:
    """Module-level statements that run work when the module is imported."""
    out = []
    for stmt in tree.body:
        if isinstance(stmt, _ALLOWED_TOPLEVEL):
            continue
        if isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Constant):
            continue  # docstring
        if isinstance(stmt, ast.If):
            test_names = {
                n.id for n in ast.walk(stmt.test) if isinstance(n, ast.Name)
            } | {n.attr for n in ast.walk(stmt.test) if isinstance(n, ast.Attribute)}
            if test_names & {"__name__", "TYPE_CHECKING"}:
                continue
        if isinstance(stmt, ast.Try) and all(
            isinstance(s, (ast.Import, ast.ImportFrom)) for s in stmt.body
        ):
            continue  # optional-dependency idiom
        out.append(stmt)
    return out


def _import_side_effects(tree: ast.Module) -> list[tuple[int, str]]:
    return [(stmt.lineno, type(stmt).__name__) for stmt in _import_time_statements(tree)]


def _assigned_names(stmt: ast.stmt) -> list[str]:
    """The plain names a module-level assignment binds, tuples unpacked."""
    if isinstance(stmt, ast.Assign):
        targets = stmt.targets
    elif isinstance(stmt, (ast.AnnAssign, ast.AugAssign)):
        targets = [stmt.target]
    else:
        return []
    flat = [e for t in targets for e in (t.elts if isinstance(t, (ast.Tuple, ast.List)) else [t])]
    return [target.id for target in flat if isinstance(target, ast.Name)]


def _made_here(tree: ast.Module) -> set[str]:
    """Names the module assigns or defines at its top level."""
    names: set[str] = set()
    for stmt in tree.body:
        names.update(_assigned_names(stmt))
        if isinstance(stmt, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            names.add(stmt.name)
    return names


# Methods that set an object up rather than set it going.
_WIRING = ("add", "include", "register", "mount", "connect", "set", "configure", "install")
# Registration reads the same whoever owns the registry (admin.site.register).
_REGISTERS = ("register", "connect")


def _is_wiring(stmt: ast.stmt, made_here: set[str]) -> bool:
    """A call that sets up an object this module made (``app.include_router(…)``,
    ``logger.setLevel(…)``) or registers something with a registry. Running the
    object (``app.run()``, ``conn.execute(…)``) is work."""
    call = stmt.value if isinstance(stmt, ast.Expr) else None
    if not isinstance(call, ast.Call) or not isinstance(call.func, ast.Attribute):
        return False
    method, receiver = call.func.attr, call.func.value
    if method.startswith(_REGISTERS) or _names_all(stmt):
        return True
    return isinstance(receiver, ast.Name) and receiver.id in made_here and method.startswith(_WIRING)


def _import_work(tree: ast.Module) -> list[tuple[int, str]]:
    made_here = _made_here(tree)
    return [
        (stmt.lineno, type(stmt).__name__)
        for stmt in _import_time_statements(tree)
        if not _is_wiring(stmt, made_here)
    ]


def _annotation_words(tree: ast.Module) -> set[str]:
    """Words inside string annotations (forward references count as usage)."""
    words: set[str] = set()
    for node in ast.walk(tree):
        for ann in (getattr(node, "annotation", None), getattr(node, "returns", None)):
            if ann is None:
                continue
            for sub in ast.walk(ann):
                if isinstance(sub, ast.Constant) and isinstance(sub.value, str):
                    words.update(re.findall(r"\w+", sub.value))
    return words


def _unused_imports(tree: ast.Module, relpath: str) -> list[tuple[int, str]]:
    if relpath.rsplit("/", 1)[-1] == "__init__.py":
        return []
    bound: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                bound.append((node.lineno, alias.asname or alias.name.split(".")[0]))
        elif isinstance(node, ast.ImportFrom):
            if node.module == "__future__":
                continue  # compiler directive, never referenced by name
            for alias in node.names:
                if alias.name == "*":
                    return []
                bound.append((node.lineno, alias.asname or alias.name))
    used: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Name):
            used.add(node.id)
        elif isinstance(node, ast.Attribute):
            base = node.value
            while isinstance(base, ast.Attribute):
                base = base.value
            if isinstance(base, ast.Name):
                used.add(base.id)
    used |= _annotation_words(tree)
    return [(lineno, name) for lineno, name in bound if name not in used]


def _names_all(stmt: ast.stmt) -> bool:
    """``__all__ = …``, ``__all__ += …``, ``__all__.extend(…)``, ``__all__.append(…)``."""
    if "__all__" in _assigned_names(stmt):
        return True
    call = stmt.value if isinstance(stmt, ast.Expr) else None
    receiver = call.func.value if isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute) else None
    return isinstance(receiver, ast.Name) and receiver.id == "__all__"


def _exported(tree: ast.Module) -> set[str]:
    """Names the module imports in order to hand on: those listed in
    ``__all__`` and those imported under their own name (``import x as x``)."""
    names: set[str] = set()
    for stmt in tree.body:
        if isinstance(stmt, (ast.Import, ast.ImportFrom)):
            names.update(a.asname for a in stmt.names if a.asname == a.name.split(".")[-1])
        elif _names_all(stmt):
            names.update(
                node.value
                for node in ast.walk(stmt)
                if isinstance(node, ast.Constant) and isinstance(node.value, str)
            )
    return names


def _unexported_unused_imports(tree: ast.Module, relpath: str) -> list[tuple[int, str]]:
    exported = _exported(tree)
    return [hit for hit in _unused_imports(tree, relpath) if hit[1] not in exported]


_MUTABLE_FACTORIES = frozenset({"list", "dict", "set"})


def _is_mutable_default(default: ast.expr | None) -> bool:
    if isinstance(default, (ast.List, ast.Dict, ast.Set)):
        return True
    return (
        isinstance(default, ast.Call)
        and isinstance(default.func, ast.Name)
        and default.func.id in _MUTABLE_FACTORIES
    )


def _dangerous(tree: ast.Module) -> list[tuple[int, str]]:
    out = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name) and node.func.id in ("eval", "exec"):
                out.append((node.lineno, node.func.id))
            # builtins.eval(x) is the no-import-needed disguise; a broader
            # `.eval` match would false-positive on e.g. torch's model.eval().
            # Renamed-module bypasses remain an accepted residual (Task 8 pin).
            elif (
                isinstance(node.func, ast.Attribute)
                and node.func.attr in ("eval", "exec")
                and isinstance(node.func.value, ast.Name)
                and node.func.value.id == "builtins"
            ):
                out.append((node.lineno, f"builtins.{node.func.attr}"))
            if any(
                kw.arg == "shell"
                and isinstance(kw.value, ast.Constant)
                and kw.value.value is True
                for kw in node.keywords
            ):
                out.append((node.lineno, "shell=True"))
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            defaults = list(node.args.defaults) + list(node.args.kw_defaults)
            for default in defaults:
                if _is_mutable_default(default):
                    out.append((node.lineno, node.name))
    return out


class CodeHygiene(Commandment):
    number = NUMBER
    name = NAME
    RuleConfig = RuleConfig

    def evaluate(self, codebase, config: RuleConfig) -> CommandmentResult:
        files = [f for f in codebase.files if not f.is_test]
        if not files:
            return self.not_measured()

        violations = []
        for source in files:
            tree = parse_file(source)
            if tree is None:
                continue
            findings = [
                ("missing_docstring", _missing_docstrings(tree, source.relpath)),
                ("resource_unsafe", _unsafe_opens(tree)),
                ("import_side_effect", _import_side_effects(tree)),
                ("unused_import", _unused_imports(tree, source.relpath)),
                ("dangerous_construct", _dangerous(tree)),
            ]
            for reason, hits in findings:
                for lineno, name in hits:
                    violations.append(
                        {
                            "file": source.relpath,
                            "line": lineno,
                            "function": name,
                            "reason": reason,
                        }
                    )

        kloc = max(sum(f.non_blank_loc for f in files), 1) / 1000
        per_kloc = len(violations) / kloc
        score = clamp(100 - config.slope * per_kloc)
        counts: dict[str, int] = {}
        for v in violations:
            counts[v["reason"]] = counts.get(v["reason"], 0) + 1
        violations.sort(key=lambda v: v["line"])
        return CommandmentResult(
            number=NUMBER,
            name=NAME,
            metric=round(per_kloc, 2),
            score_contribution=score,
            status="measured",
            detail={**counts, "files": len(files)},
            violations=violations[:50],
        )

    def detect(self, codebase, config: RuleConfig) -> list[Violation] | None:
        found: list[Violation] = []
        measured = False
        for source in codebase.files:
            tree = None if source.is_test else parse_file(source)
            if tree is None:
                continue
            measured = True
            enclosing = symbol_at(tree)
            # No ``missing_docstring`` here: on the corpus it flagged the clean
            # tier more than the primitive one, and it rewards docstrings that
            # only repeat the name (docs/lessons.md, 2026-12-11).
            findings = [
                ("resource_unsafe", _unsafe_opens(tree)),
                ("import_side_effect", _import_work(tree)),
                ("unused_import", _unexported_unused_imports(tree, source.relpath)),
                ("dangerous_construct", _dangerous(tree)),
            ]
            for reason, hits in findings:
                for lineno, name in hits:
                    # An import is known by the name it binds; anything else
                    # by the function or class it sits in.
                    symbol = name if reason == "unused_import" else enclosing(lineno)
                    found.append(
                        Violation(
                            commandment=NUMBER,
                            reason=reason,
                            file=source.relpath,
                            line=lineno,
                            end_line=lineno,
                            symbol=symbol,
                            detail={"what": name},
                        )
                    )
        if not measured:
            return None
        return sorted(found, key=lambda v: (v.file, v.line, v.reason))
