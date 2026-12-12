"""Commandment 17 — No commented-out code.

Flags commented-out code, reason ``commented_out_code``: within each block of
consecutive own-line ``#`` comments (read ``MAX_BLOCK`` lines at a time), the
largest stretch of at least ``min_run`` lines that, uncommented and
dedented, parses as Python, has code-ish punctuation, and holds a statement
that does something (not a bare value or a bare annotation, which is how
prose and examples parse). The Span is that stretch of comment lines, so the
share charges one statement per comment line; the symbol is the function or
class around it. ``None`` when no file parses.
"""

from __future__ import annotations

import ast
import textwrap
import warnings
from dataclasses import dataclass

from ..models import Comment, SourceFile, Violation
from ._ast_helpers import parse_file, symbol_at
from .base import Commandment

NUMBER = 17
NAME = "No commented-out code"


@dataclass(frozen=True)
class RuleConfig:
    min_run: int = 2


def _largest_code_subrun(block_lines: list[str], min_run: int) -> tuple[int, str] | None:
    """Return (offset, code) of the largest contiguous sub-block that reads as code.

    Tries the widest windows first so a leading prose header is skipped.
    """
    n = len(block_lines)
    for width in range(n, min_run - 1, -1):
        for offset in range(0, n - width + 1):
            window = block_lines[offset : offset + width]
            code = "\n".join(window)
            if _reads_as_code(code):
                return offset, code
    return None


MAX_BLOCK = 30  # comment lines searched together for commented-out code


def _does_something(statement: ast.stmt) -> bool:
    """Not a bare value (``"2005-07-29"``, ``{host}``) or a bare annotation
    (``note: this``): prose and examples parse as those."""
    if isinstance(statement, ast.Expr):
        return isinstance(statement.value, (ast.Call, ast.Await, ast.Yield, ast.YieldFrom))
    if isinstance(statement, ast.AnnAssign):
        return statement.value is not None
    return True


def _reads_as_code(code: str) -> bool:
    """The lines parse as Python once dedented (code commented out inside a
    function shares an indent), contain code punctuation, and some statement
    does something."""
    code = textwrap.dedent(code)
    if not any(ch in code for ch in "=()[].:"):
        return False
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")  # e.g. an invalid escape in prose
            tree = ast.parse(code)
    except (SyntaxError, ValueError, RecursionError):
        return False
    return any(_does_something(statement) for statement in tree.body)


def _comment_blocks(comments: tuple[Comment, ...]) -> list[list[Comment]]:
    """Own-line comments grouped into blocks of consecutive lines."""
    blocks: list[list[Comment]] = []
    for comment in comments:
        if not comment.own_line:
            continue
        if blocks and blocks[-1][-1].line == comment.line - 1:
            blocks[-1].append(comment)
        else:
            blocks.append([comment])
    return blocks


def _uncommented(comment: Comment) -> str:
    content = comment.text[1:]
    return content[1:] if content.startswith(" ") else content


def _code_spans(source: SourceFile, min_run: int) -> list[tuple[int, int]]:
    """(first line, last line) of each stretch of commented-out code."""
    spans = []
    for whole in _comment_blocks(source.comments):
        # The search tries every window of a block, which is cubic in its
        # length; a long block is read a stretch at a time.
        for start in range(0, len(whole), MAX_BLOCK):
            block = whole[start : start + MAX_BLOCK]
            found = _largest_code_subrun([_uncommented(c) for c in block], min_run)
            if found is not None:
                offset, code = found
                first = block[offset].line
                spans.append((first, first + code.count("\n")))
    return spans


class NoCommentedOutCode(Commandment):
    number = NUMBER
    name = NAME
    RuleConfig = RuleConfig

    def detect(self, codebase, config: RuleConfig) -> list[Violation] | None:
        found: list[Violation] = []
        measured = False
        for source in codebase.files:
            tree = parse_file(source)
            if tree is None:
                continue
            measured = True
            symbol = symbol_at(source)
            found.extend(
                Violation(
                    commandment=NUMBER,
                    reason="commented_out_code",
                    file=source.relpath,
                    line=first,
                    end_line=last,
                    symbol=symbol(first),
                )
                for first, last in _code_spans(source, config.min_run)
            )
        return found if measured else None
