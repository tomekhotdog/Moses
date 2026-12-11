"""Commandment 15 — Command–query separation.

A violator: a function that returns non-None *and* mutates non-local state
(assignment to attribute / subscript / nonlocal / global).
Metric: violators / total. Curve: 100 − 500·M.

Score v3 (``detect``) flags the function, reason ``mixed_command_query``, when
its own body (not a function, lambda or class inside it) returns a value and
changes state that outlives the call: it assigns to an attribute or an item
of something it did not make, or rebinds a name it declared ``global`` or
``nonlocal``. Unlike ``evaluate``:

- filling in an object the function made (``totals = {}`` then
  ``totals[k] = v``; ``response = Response()`` then ``response.status =
  200``) changes nothing outside: the object is the function's own until it
  is returned. A local bound to a name, an attribute or an item (an alias),
  by a loop or by unpacking is not the function's own;
- the ``**kwargs`` dict is made for the call: filling it in changes
  nothing outside;
- ``return self`` hands back the receiver of a fluent command, not an
  answer; so does returning the object the function changed (a decorator
  that marks its function and returns it, an auth hook that signs the
  request it was handed and returns it).

The Span is the function, the symbol its qualified name, the detail
``changes`` (the first state changed, as written). ``None`` when the
Codebase has no function.
"""

from __future__ import annotations

import ast
from dataclasses import dataclass

from ..models import CommandmentResult, Violation
from ._ast_helpers import clamp, iter_functions, own_nodes
from .base import Commandment

NUMBER = 15
NAME = "Command-query separation"


@dataclass(frozen=True)
class RuleConfig:
    slope: float = 500.0


def _returns_value(node) -> bool:
    for child in ast.walk(node):
        if isinstance(child, ast.Return) and child.value is not None:
            # Ignore `return None` literal.
            if isinstance(child.value, ast.Constant) and child.value.value is None:
                continue
            return True
    return False


def _mutates_nonlocal_state(node) -> bool:
    for child in ast.walk(node):
        if isinstance(child, (ast.Global, ast.Nonlocal)):
            return True
        if isinstance(child, (ast.Assign, ast.AugAssign, ast.AnnAssign)):
            targets = child.targets if isinstance(child, ast.Assign) else [child.target]
            for tgt in targets:
                if isinstance(tgt, (ast.Attribute, ast.Subscript)):
                    return True
    return False


class CommandQuery(Commandment):
    number = NUMBER
    name = NAME
    RuleConfig = RuleConfig

    def evaluate(self, codebase, config: RuleConfig) -> CommandmentResult:
        total = 0
        violations = []
        for f in iter_functions(codebase):
            total += 1
            if _returns_value(f.node) and _mutates_nonlocal_state(f.node):
                violations.append(
                    {
                        "file": f.file.relpath,
                        "line": f.lineno,
                        "function": f.qualname or f.name,
                    }
                )

        if total == 0:
            return self.not_measured()

        m = len(violations) / total
        score = clamp(100 - config.slope * m)

        return CommandmentResult(
            number=NUMBER,
            name=NAME,
            metric=round(m, 3),
            score_contribution=score,
            status="measured",
            detail={"violators": len(violations), "total": total},
            violations=violations[:50],
        )

    def detect(self, codebase, config: RuleConfig) -> list[Violation] | None:
        found = []
        judged = False
        for f in iter_functions(codebase):
            judged = True
            nodes = list(own_nodes(f.node))
            changes = _outliving_changes(f.node, nodes)
            if not changes:
                continue
            # Handing back what it changed is the shape of ``return self``.
            handed_back = {
                root.id
                for root in (_root(target) for target in changes if not isinstance(target, ast.Name))
                if isinstance(root, ast.Name)
            }
            if any(
                _answers(node) and not (isinstance(node.value, ast.Name) and node.value.id in handed_back)
                for node in nodes
            ):
                first = min(changes, key=lambda target: (target.lineno, target.col_offset))
                found.append(
                    Violation(
                        commandment=NUMBER,
                        reason="mixed_command_query",
                        file=f.file.relpath,
                        line=f.node.lineno,
                        end_line=f.node.end_lineno or f.node.lineno,
                        symbol=f.qualname or f.name,
                        detail={"changes": ast.unparse(first)},
                    )
                )
        return sorted(found, key=lambda v: (v.file, v.line)) if judged else None


_ALIASES = (ast.Name, ast.Attribute, ast.Subscript, ast.Starred)
_DEFINITIONS = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)


def _answers(node: ast.AST) -> bool:
    """A ``return`` of a value: not a bare ``return``, ``return None`` or the
    ``return self`` of a fluent command."""
    if not isinstance(node, ast.Return) or node.value is None:
        return False
    value = node.value
    if isinstance(value, ast.Constant) and value.value is None:
        return False
    return not (isinstance(value, ast.Name) and value.id == "self")


def _made_here(nodes: list[ast.AST]) -> set[str]:
    """Locals bound only to objects the function made: every binding is a
    plain assignment of something that is not an alias (a name, an
    attribute, an item), or a ``def`` or ``class``."""
    made: set[str] = set()
    other: set[str] = set()
    plain: set[int] = set()  # the Name targets of plain assignments
    for node in nodes:
        if isinstance(node, _DEFINITIONS):
            made.add(node.name)
        elif isinstance(node, (ast.Assign, ast.AnnAssign)) and node.value is not None:
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            for target in targets:
                if isinstance(target, ast.Name):
                    plain.add(id(target))
                    (other if isinstance(node.value, _ALIASES) else made).add(target.id)
    for node in nodes:
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store) and id(node) not in plain:
            other.add(node.id)  # a loop, unpacking, with, walrus or except binding
    return made - other


def _root(target: ast.expr) -> ast.expr:
    while isinstance(target, (ast.Attribute, ast.Subscript)):
        target = target.value
    return target


def _outliving_changes(function: ast.AST, nodes: list[ast.AST]) -> list[ast.expr]:
    """The targets of assignments, in ``nodes`` (the own body of
    ``function``), that change state outliving the call. The ``**kwargs``
    dict is made for the call, unless the body rebinds the name."""
    declared = {
        name for node in nodes if isinstance(node, (ast.Global, ast.Nonlocal)) for name in node.names
    }
    made = _made_here(nodes)
    keywords = function.args.kwarg
    if keywords is not None and not any(
        isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store) and node.id == keywords.arg
        for node in nodes
    ):
        made.add(keywords.arg)
    made -= declared
    changes = []
    for node in nodes:
        if not isinstance(node, (ast.Assign, ast.AugAssign, ast.AnnAssign)):
            continue
        targets = node.targets if isinstance(node, ast.Assign) else [node.target]
        for target in targets:
            if isinstance(target, ast.Name):
                if target.id in declared:
                    changes.append(target)
            elif isinstance(target, (ast.Attribute, ast.Subscript)):
                root = _root(target)
                if not (isinstance(root, ast.Name) and root.id in made):
                    changes.append(target)
    return changes
