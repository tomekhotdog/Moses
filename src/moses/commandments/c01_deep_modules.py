"""Commandment 1 — Deep modules.

Per file: impl_LOC / API_surface, where API_surface = Σ(1 + param_count) over
public funcs/methods (skip self/cls, treat _-prefixed as private, dunders count).
Average across files. Curve: 10·M, saturates at 10 (i.e. score 100 at M ≥ 10).

Score v3 (``detect``) flags the module instead of averaging, reason
``shallow_module``: depth = statements of the module / public surface, below
``depth_budget``. The Span is the module. Against ``evaluate``:

- size is counted in statements (docstrings aside), not lines, so re-wrapping
  a module or commenting it does not deepen it;
- the surface is what a caller can reach: public functions, and public
  methods of public classes. Closures, private helpers and the members of a
  private class are implementation (``evaluate`` counts every ``def``), and
  ``@overload`` signatures, abstract methods and property setters and
  deleters add nothing to it;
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
from ._ast_helpers import clamp, decorator_names, is_private, mean, param_names, parse_file, statement_lines
from .base import Commandment

NUMBER = 1
NAME = "Deep modules"


@dataclass(frozen=True)
class RuleConfig:
    multiplier: float = 10.0
    # Score v3: statements per unit of public surface below which a module is
    # flagged. "Lines / surface < 3" flagged 41 of the 651 Benchmark modules
    # it judged; in statements, with the surface narrowed to what a caller
    # can reach, 1.5 flags 24 of 647, 1.7 flags 42 and 1.75 flags 46.
    depth_budget: float = 1.7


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


def _public_surface(tree: ast.Module) -> int:
    """Σ(1 + parameters) over what a caller of the module can reach: public
    functions, and public methods of public classes. A closure, a private
    helper and anything inside a private class are implementation; an
    ``@overload`` signature, an abstract method and a property's setter or
    deleter add nothing to the surface."""
    surface = 0
    pending: list[ast.AST] = [tree]
    while pending:
        node = pending.pop()
        if isinstance(node, _DEFS):
            if not is_private(node.name) and not _NO_SURFACE & set(decorator_names(node)):
                surface += 1 + len(param_names(node, skip_self=True))
        elif not (isinstance(node, ast.ClassDef) and is_private(node.name)):
            pending.extend(child for child in ast.iter_child_nodes(node) if isinstance(child, ast.stmt))
    return surface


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
        found = []
        judged = False
        for source in codebase.files:
            tree = parse_file(source)
            surface = _public_surface(tree) if tree is not None else 0
            if not surface:
                continue
            judged = True
            statements = len(statement_lines(source))
            depth = statements / surface
            if depth < config.depth_budget:
                found.append(
                    Violation(
                        commandment=NUMBER,
                        reason="shallow_module",
                        file=source.relpath,
                        line=1,
                        end_line=max(1, source.loc),
                        detail={"depth": round(depth, 2), "statements": statements, "surface": surface},
                    )
                )
        return found if judged else None
