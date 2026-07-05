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

from ..models import CommandmentResult
from ._ast_helpers import clamp, is_dunder, is_private, parse_file
from .base import Commandment

NUMBER = 7
NAME = "Code hygiene"


@dataclass(frozen=True)
class RuleConfig:
    slope: float = 8.0


# TinyType-family exclusion for the docstring check; mirrors the shape of
# c30_pattern_parsimony._is_excluded (kept local on purpose — helper-sharing
# promotion is a later, deliberate step).
_DATA_BASES = frozenset(
    {"Enum", "IntEnum", "StrEnum", "Flag", "IntFlag", "NamedTuple", "Protocol",
     "Exception", "BaseException"}
)


def _base_names(cls: ast.ClassDef) -> list[str]:
    names = []
    for base in cls.bases:
        if isinstance(base, ast.Name):
            names.append(base.id)
        elif isinstance(base, ast.Attribute):
            names.append(base.attr)
    return names


def _decorator_names(node) -> list[str]:
    names = []
    for dec in node.decorator_list:
        target = dec.func if isinstance(dec, ast.Call) else dec
        if isinstance(target, ast.Name):
            names.append(target.id)
        elif isinstance(target, ast.Attribute):
            names.append(target.attr)
    return names


def _is_data_type(cls: ast.ClassDef) -> bool:
    """TinyType-family classes are data, not API surface demanding prose."""
    if "dataclass" in _decorator_names(cls):
        return True
    bases = set(_base_names(cls))
    if bases & _DATA_BASES:
        return True
    return any(b.endswith("Error") or b.endswith("Exception") for b in bases)


def _missing_docstrings(tree: ast.Module, relpath: str) -> list[tuple[int, str]]:
    if relpath.rsplit("/", 1)[-1].startswith("_"):
        return []  # private modules are not public API
    out = []
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            if is_private(node.name) or is_dunder(node.name):
                continue
            if isinstance(node, ast.ClassDef) and _is_data_type(node):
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


def _import_side_effects(tree: ast.Module) -> list[tuple[int, str]]:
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
        out.append((stmt.lineno, type(stmt).__name__))
    return out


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
