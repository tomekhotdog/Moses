"""Commandment 16 — DRY.

Finds Clones (see ``_clones``): runs of sibling statements inside a function
whose normalised syntax tree occurs elsewhere in the Codebase, at least
``min_clone_nodes`` syntax nodes in size. Shape leaves out what a
copy-and-adapt edit changes (names of variables and parameters, literals,
annotations, docstrings) and keeps what makes code do the same thing.
Overlapping runs in one file are merged, so each copy of a duplicated block
is one Violation, reason ``clone``: its Span is that copy's statements, the
symbol the function holding it, the detail ``nodes`` (the size of its
largest run) and ``also_at`` (``file:line`` of another copy). Code at module
or class level is not searched. ``None`` when no file parses.
"""

from __future__ import annotations

from dataclasses import dataclass

from ..models import Violation
from ._ast_helpers import parse_file
from ._clones import find_clones
from .base import Commandment

NUMBER = 16
NAME = "DRY"


@dataclass(frozen=True)
class RuleConfig:
    # Size, in syntax nodes, of the smallest run of statements that counts as a Clone.
    min_clone_nodes: int = 30


class DRY(Commandment):
    number = NUMBER
    name = NAME
    RuleConfig = RuleConfig

    def detect(self, codebase, config: RuleConfig) -> list[Violation] | None:
        if not any(parse_file(source) is not None for source in codebase.files):
            return None
        return [
            Violation(
                commandment=NUMBER,
                reason="clone",
                file=clone.file,
                line=clone.line,
                end_line=clone.end_line,
                symbol=clone.symbol,
                detail={"nodes": clone.nodes, "also_at": clone.also_at},
            )
            for clone in find_clones(codebase, config.min_clone_nodes)
        ]
