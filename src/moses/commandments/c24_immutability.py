"""Commandment 24 — Prefer immutability.

Flags the statement, reason ``reassigned_local``, for a plain assignment (``=``, or an annotated one with
a value) to a local of the function's own scope that another plain
assignment has already bound on a path reaching it. Paths are read from the
structure, not from values: two assignments in different arms of one
``if``/``elif``/``else``, in different cases of one ``match``, or in
different handlers of one ``try`` (or a handler and its ``else``) are not on
one path, and neither are an assignment followed in its block by a
``return`` or ``raise`` and anything after that block. A loop's back edge is
not followed: the one assignment inside a loop body is not a reassignment of
itself. The Span is the whole reassigning statement (with its column), the
symbol the function, the detail ``names``. Augmented assignments, loop
variables and ``with`` targets are not plain assignments, and names declared
``global`` or ``nonlocal`` are not locals. ``None`` when no function plainly
assigns a local.
"""

from __future__ import annotations

import ast
from dataclasses import dataclass

from ..models import Violation
from ._ast_helpers import FunctionInfo, iter_functions, own_nodes
from .base import Commandment

NUMBER = 24
NAME = "Prefer immutability"


@dataclass(frozen=True)
class RuleConfig:
    pass


def _names_in_target(tgt: ast.AST) -> list[str]:
    if isinstance(tgt, ast.Name):
        return [tgt.id]
    names = []
    if isinstance(tgt, (ast.Tuple, ast.List)):
        for el in tgt.elts:
            names.extend(_names_in_target(el))
    return names


class Immutability(Commandment):
    number = NUMBER
    name = NAME
    RuleConfig = RuleConfig

    def detect(self, codebase, config: RuleConfig) -> list[Violation] | None:
        found = []
        judged = False
        for f in iter_functions(codebase):
            assigned, flagged = _reassignments(f)
            judged = judged or assigned
            found.extend(flagged)
        return sorted(found, key=lambda v: (v.file, v.line)) if judged else None


# Where a statement sits: for each enclosing block, from the function down,
# (id of the statement owning the block, which block of it, index in it).
_Place = tuple[tuple[int, tuple, int], ...]
_PLAIN = (ast.Assign, ast.AnnAssign)
_ENDS_PATH = (ast.Return, ast.Raise)
_NESTED_SCOPES = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)


def _blocks(statement: ast.AST) -> list[tuple[tuple, list[ast.stmt]]]:
    """The statement lists inside ``statement``, each with a key naming
    which block of it the list is."""
    if isinstance(statement, ast.Match):
        return [(("case", i), case.body) for i, case in enumerate(statement.cases)]
    blocks = [((name,), getattr(statement, name, None)) for name in ("body", "orelse", "finalbody")]
    blocks += [(("handler", i), handler.body) for i, handler in enumerate(getattr(statement, "handlers", ()))]
    return [(key, body) for key, body in blocks if isinstance(body, list) and body]


def _exclusive(owner: ast.AST, first: tuple, second: tuple) -> bool:
    """Whether two blocks of one statement never both run in one pass."""
    if isinstance(owner, (ast.If, ast.Match)):
        return True  # if: body against orelse; match: one case against another
    if isinstance(owner, (ast.Try, getattr(ast, "TryStar", ast.Try))):
        kinds = {first[0], second[0]}
        return kinds == {"handler"} or kinds == {"handler", "orelse"}
    return False


def _plain_statements(function: ast.AST) -> tuple[list[tuple[ast.stmt, _Place]], dict[int, ast.AST]]:
    """The plain assignments of ``function``'s own body with their places,
    in source order, and every compound statement by id."""
    found: list[tuple[ast.stmt, _Place]] = []
    owners: dict[int, ast.AST] = {id(function): function}
    pending: list[tuple[ast.AST, tuple, list[ast.stmt], _Place]] = [(function, ("body",), function.body, ())]
    while pending:
        owner, key, body, place = pending.pop()
        for index, statement in enumerate(body):
            here = (*place, (id(owner), key, index))
            if isinstance(statement, _PLAIN) and getattr(statement, "value", None) is not None:
                found.append((statement, here))
            if isinstance(statement, _NESTED_SCOPES):
                continue
            owners[id(statement)] = statement
            pending.extend((statement, inner_key, inner, here) for inner_key, inner in _blocks(statement))
    found.sort(key=lambda item: (item[0].lineno, item[0].col_offset))
    return found, owners


def _block_of(owners: dict[int, ast.AST], step: tuple[int, tuple, int]) -> list[ast.stmt]:
    owner_id, key, _index = step
    owner = owners[owner_id]
    if key[0] == "case":
        return owner.cases[key[1]].body
    if key[0] == "handler":
        return owner.handlers[key[1]].body
    return getattr(owner, key[0])


def _reaches(earlier: _Place, later: _Place, owners: dict[int, ast.AST]) -> bool:
    """Whether a pass through the statement at ``earlier`` can go on to the
    statement at ``later``, which comes after it in the source."""
    depth = 0
    while depth < min(len(earlier), len(later)) and earlier[depth] == later[depth]:
        depth += 1
    if depth == len(earlier) or depth == len(later):
        return True  # one holds the other
    (owner, first_key, first_index), (_owner, second_key, second_index) = earlier[depth], later[depth]
    if first_key != second_key and _exclusive(owners[owner], first_key, second_key):
        return False
    # Leaving the blocks around ``earlier``: a return or raise on the way out
    # ends every path from it.
    for level, step in enumerate(earlier[depth:], start=depth):
        block = _block_of(owners, step)
        stop = second_index if level == depth and first_key == second_key else len(block)
        if any(isinstance(statement, _ENDS_PATH) for statement in block[step[2] + 1 : stop]):
            return False
    return True


def _target_names(statement: ast.stmt) -> list[str]:
    targets = statement.targets if isinstance(statement, ast.Assign) else [statement.target]
    names: list[str] = []
    for target in targets:
        names.extend(_names_in_target(target))
        if isinstance(target, (ast.Tuple, ast.List)):
            names.extend(
                element.value.id
                for element in target.elts
                if isinstance(element, ast.Starred) and isinstance(element.value, ast.Name)
            )
    return names


def _reassignments(f: FunctionInfo) -> tuple[bool, list[Violation]]:
    """Whether ``f`` plainly assigns a local, and a Violation for each of its
    statements that plainly reassigns one."""
    plain, owners = _plain_statements(f.node)
    shared = {
        name
        for node in own_nodes(f.node)
        if isinstance(node, (ast.Global, ast.Nonlocal))
        for name in node.names
    }
    seen: dict[str, list[_Place]] = {}
    found = []
    for statement, place in plain:
        names = [name for name in dict.fromkeys(_target_names(statement)) if name not in shared]
        again = sorted(
            name for name in names if any(_reaches(before, place, owners) for before in seen.get(name, ()))
        )
        for name in names:
            seen.setdefault(name, []).append(place)
        if again:
            found.append(
                Violation(
                    commandment=NUMBER,
                    reason="reassigned_local",
                    file=f.file.relpath,
                    line=statement.lineno,
                    end_line=statement.end_lineno or statement.lineno,
                    symbol=f.qualname or f.name,
                    detail={"names": again},
                    column=statement.col_offset,
                )
            )
    return bool(seen), found
