"""Commandment 1 — Deep modules.

Per file: impl_LOC / API_surface, where API_surface = Σ(1 + param_count) over
public funcs/methods (skip self/cls, treat _-prefixed as private, dunders count).
Average across files. Curve: 10·M, saturates at 10 (i.e. score 100 at M ≥ 10).

Score v3 (``detect``) flags the module instead of averaging, reason
``shallow_module``: depth = statements of the module / public surface, below
``depth_budget``. A shallow module is flagged at its evidence, the public
signatures a caller must learn: one Violation per function on the surface,
spanning its ``def`` statement. Spanning the module made the share follow the
module's size (httpx's 2,000-line client, fastapi's 5,000-line
``applications.py``) and judged a one-file Codebase all or nothing. Against
``evaluate``:

- size is counted in statements (docstrings aside), not lines, so re-wrapping
  a module or commenting it does not deepen it;
- the surface is what a caller can reach: public functions, and public
  methods of public classes. Closures, private helpers and the members of a
  private class are implementation (``evaluate`` counts every ``def``), and
  ``@overload`` signatures, abstract methods and property setters and
  deleters add nothing to it, and neither does a function registered on an
  object of the module (``@router.get("/")``, ``@cli.command()``,
  ``@bp.route``), which that object calls, not a caller of the module;
- a method that implements or overrides a method of a class of the Codebase
  above its own adds nothing either: its signature is the contract's, counted
  once, in the contract's module (an exception hierarchy, the implementations
  of a store). A method the subclass adds is surface. A ``Protocol`` is
  judged as an abstract base is: its methods are declarations, and a class
  that defines all of them implements it without naming it (``typing``'s
  own idiom), so its versions of them add nothing;
- a module with no public function is not judged, and ``None`` is returned
  when no module is.

What is flagged and may be argued with: a module that only declares a
contract without ``abc`` (stubs raising ``NotImplementedError``, a null
implementation) is shallow by this measure, and so is a facade of wide signatures that forward to one
function (``requests.api``, ``httpx._api``).
"""

from __future__ import annotations

import ast
from dataclasses import dataclass

from ..models import CommandmentResult, Violation
from ._class_index import ClassIndex
from ._ast_helpers import (
    base_names,
    clamp,
    decorator_names,
    def_span,
    is_private,
    mean,
    param_names,
    parse_file,
    statement_lines,
)
from .base import Commandment

NUMBER = 1
NAME = "Deep modules"


@dataclass(frozen=True)
class RuleConfig:
    multiplier: float = 10.0
    # Budget from the 80-repository Benchmark (2026-12-11): statement-weighted
    # 90th percentile of the pooled units, 2.82 (p70 4.22, p80 3.54): a module
    # is flagged when its statements per unit of public surface fall below it.
    # The outer decile, not the 80th percentile: at 3.5 the Idioms check
    # failed on exception hierarchies and contract implementations, and a
    # shallow module is a module-level smell, judged at the outer decile.
    depth_budget: float = 2.8


def _api_surface_and_impl(tree: ast.Module, source) -> tuple[float, int]:
    surface = 0.0
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if is_private(node.name):
                continue
            params = param_names(node, skip_self=True)
            surface += 1 + len(params)
    impl = source.non_blank_loc
    return surface, impl


_DEFS = (ast.FunctionDef, ast.AsyncFunctionDef)

# A function so decorated adds nothing a caller must learn: a typing
# signature of the function after it, a contract a subclass fills in, or the
# setter or deleter of a property the getter already put on the surface.
_NO_SURFACE = frozenset({"overload", "abstractmethod", "setter", "deleter"})


def _module_objects(tree: ast.Module) -> set[str]:
    """The names the module itself binds at its top: by assignment, ``def``
    or ``class``. Imported names are not among them."""
    names: set[str] = set()
    for statement in tree.body:
        if isinstance(statement, (*_DEFS, ast.ClassDef)):
            names.add(statement.name)
        elif isinstance(statement, (ast.Assign, ast.AnnAssign)):
            targets = statement.targets if isinstance(statement, ast.Assign) else [statement.target]
            names.update(target.id for target in targets if isinstance(target, ast.Name))
    return names


def _registered(function: ast.FunctionDef | ast.AsyncFunctionDef, objects: set[str]) -> bool:
    """Whether a decorator registers ``function`` on one of ``objects``:
    ``@router.get("/")``, ``@cli.command()``, ``@bp.before_app_request``."""
    for decorator in function.decorator_list:
        target = decorator.func if isinstance(decorator, ast.Call) else decorator
        if (
            isinstance(target, ast.Attribute)
            and isinstance(target.value, ast.Name)
            and target.value.id in objects
        ):
            return True
    return False


def _surface_defs(tree: ast.Module) -> list[tuple[str, ast.FunctionDef | ast.AsyncFunctionDef]]:
    """(qualified name, node) of each function a caller of the module can
    reach: public functions, and public methods of public classes, in source
    order. A closure, a private helper and anything inside a private class are
    implementation; an ``@overload`` signature, an abstract method, a
    property's setter or deleter and a function registered on an object of
    the module add nothing to the surface."""
    objects = _module_objects(tree)
    found = []
    pending: list[tuple[ast.AST, str]] = [(tree, "")]
    while pending:
        node, prefix = pending.pop()
        if isinstance(node, _DEFS):
            if (
                not is_private(node.name)
                and not _NO_SURFACE & set(decorator_names(node))
                and not _registered(node, objects)
            ):
                found.append((f"{prefix}{node.name}", node))
        elif not (isinstance(node, ast.ClassDef) and is_private(node.name)):
            if isinstance(node, ast.ClassDef):
                prefix = f"{prefix}{node.name}."
            children = [child for child in ast.iter_child_nodes(node) if isinstance(child, ast.stmt)]
            pending.extend((child, prefix) for child in reversed(children))
    return found


def _method_names(cls: ast.ClassDef) -> frozenset[str]:
    return frozenset(member.name for member in cls.body if isinstance(member, _DEFS))


def _protocols(index: ClassIndex) -> list[frozenset[str]]:
    """The method names of each ``Protocol`` of the Codebase that has any."""
    found = (_method_names(entry.node) for entry in index.classes if "Protocol" in base_names(entry.node))
    return [names for names in found if names]


def _contract_free_defs(tree: ast.Module, source, index: ClassIndex, protocols: list[frozenset[str]]):
    """``_surface_defs`` less the methods whose signature a contract of the
    Codebase chose: one that implements or overrides a method of a class
    above its own (counted once, in the contract's module), and, as for an
    abstract base, a Protocol's own methods and the methods of a class that
    implements a Protocol by defining all of them."""
    kept = []
    for symbol, node in _surface_defs(tree):
        owner, _, name = symbol.rpartition(".")
        key = index.defined(source, owner) if owner else None
        cls = index.get(key).node if key is not None else None
        if cls is not None:
            if index.overrides(source, symbol) or "Protocol" in base_names(cls):
                continue
            methods = _method_names(cls)
            if any(name in protocol and protocol <= methods for protocol in protocols):
                continue
        kept.append((symbol, node))
    return kept


def _public_surface(defs) -> int:
    """Σ(1 + parameters) over ``defs``."""
    return sum(1 + len(param_names(node, skip_self=True)) for _name, node in defs)


class DeepModules(Commandment):
    number = NUMBER
    name = NAME
    RuleConfig = RuleConfig

    def evaluate(self, codebase, config: RuleConfig) -> CommandmentResult:
        depths = []
        violations = []
        for source in codebase.files:
            tree = parse_file(source)
            if tree is None:
                continue
            surface, impl = _api_surface_and_impl(tree, source)
            if surface <= 0:
                continue
            depth = impl / surface
            depths.append(depth)
            if depth < 3:
                violations.append(
                    {
                        "file": source.relpath,
                        "line": 1,
                        "function": "<module>",
                        "depth": round(depth, 2),
                    }
                )

        if not depths:
            return self.not_measured()

        m = mean(depths)
        score = clamp(config.multiplier * m)
        violations.sort(key=lambda v: v["depth"])

        return CommandmentResult(
            number=NUMBER,
            name=NAME,
            metric=round(m, 2),
            score_contribution=score,
            status="measured",
            detail={"mean_depth": round(m, 2), "file_count": len(depths)},
            violations=violations[:50],
        )

    def detect(self, codebase, config: RuleConfig) -> list[Violation] | None:
        index = ClassIndex.of(codebase)
        protocols = _protocols(index)
        found = []
        judged = False
        for source in codebase.files:
            tree = parse_file(source)
            defs = _contract_free_defs(tree, source, index, protocols) if tree is not None else []
            surface = _public_surface(defs)
            if not surface:
                continue
            judged = True
            statements = len(statement_lines(source))
            depth = statements / surface
            if depth < config.depth_budget:
                detail = {"depth": round(depth, 2), "statements": statements, "surface": surface}
                for symbol, node in defs:
                    first, last = def_span(node)
                    found.append(
                        Violation(
                            commandment=NUMBER,
                            reason="shallow_module",
                            file=source.relpath,
                            line=first,
                            end_line=last,
                            symbol=symbol,
                            detail=detail,
                            column=node.col_offset,
                        )
                    )
        return found if judged else None
