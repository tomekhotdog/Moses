"""Commandment 17 — No commented-out code.

Runs of ≥2 consecutive `#`-comment lines whose stripped content parses as
Python via ast.parse. Metric: such runs per 1000 LOC. Curve: 100 − 20·M.
"""

from __future__ import annotations

import ast
import textwrap
import warnings
from dataclasses import dataclass

from ..models import Comment, CommandmentResult, SourceFile, Violation
from ._ast_helpers import clamp, parse_file, symbol_at
from .base import Commandment

NUMBER = 17
NAME = "No commented-out code"


@dataclass(frozen=True)
class RuleConfig:
    min_run: int = 2
    slope: float = 20.0


def _comment_runs(text: str, min_run: int) -> list[tuple[int, str]]:
    """Yield (start_line, joined_code) for runs of ≥min_run comment lines that parse.

    A run is a block of consecutive `#`-comment lines. Prose headers often
    precede the dead code (and break a whole-block parse), so within each run we
    look for the largest contiguous sub-block of ≥min_run lines that parses as
    Python.
    """
    lines = text.splitlines()
    runs = []
    i = 0
    n = len(lines)
    while i < n:
        if lines[i].lstrip().startswith("#"):
            start = i
            block_lines = []
            while i < n and lines[i].lstrip().startswith("#"):
                content = lines[i].lstrip()[1:]
                if content.startswith(" "):
                    content = content[1:]
                block_lines.append(content)
                i += 1
            found = _largest_code_subrun(block_lines, min_run)
            if found is not None:
                offset, code = found
                runs.append((start + offset + 1, code))
        else:
            i += 1
    return runs


def _largest_code_subrun(
    block_lines: list[str], min_run: int, is_code=None
) -> tuple[int, str] | None:
    """Return (offset, code) of the largest contiguous parseable sub-block.

    Tries the widest windows first so a leading prose header is skipped.
    """
    n = len(block_lines)
    for width in range(n, min_run - 1, -1):
        for offset in range(0, n - width + 1):
            window = block_lines[offset : offset + width]
            code = "\n".join(window)
            if (is_code or _parses_as_code)(code):
                return offset, code
    return None


def _parses_as_code(code: str) -> bool:
    stripped = code.strip()
    if not stripped:
        return False
    # Reject prose: must contain code-ish punctuation.
    if not any(ch in stripped for ch in "=()[].:"):
        return False
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")  # prose with a backslash in it
            tree = ast.parse(code)
    except (SyntaxError, ValueError):
        return False
    # An empty module or pure expression of a bare name is likely prose.
    return bool(tree.body)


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
    """Stricter than ``_parses_as_code``, which the v2 score keeps: the lines
    may share an indent (code commented out inside a function), and some
    statement has to do something."""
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
            found = _largest_code_subrun([_uncommented(c) for c in block], min_run, _reads_as_code)
            if found is not None:
                offset, code = found
                first = block[offset].line
                spans.append((first, first + code.count("\n")))
    return spans


class NoCommentedOutCode(Commandment):
    number = NUMBER
    name = NAME
    RuleConfig = RuleConfig

    def evaluate(self, codebase, config: RuleConfig) -> CommandmentResult:
        total_loc = 0
        violations = []
        for source in codebase.files:
            total_loc += source.non_blank_loc
            for start, code in _comment_runs(source.text, config.min_run):
                violations.append(
                    {
                        "file": source.relpath,
                        "line": start,
                        "function": "<comment>",
                        "snippet": code.splitlines()[0][:60],
                    }
                )

        if total_loc == 0:
            return self.not_measured()

        per_kloc = len(violations) / (total_loc / 1000.0)
        score = clamp(100 - config.slope * per_kloc)

        return CommandmentResult(
            number=NUMBER,
            name=NAME,
            metric=round(per_kloc, 2),
            score_contribution=score,
            status="measured",
            detail={"commented_runs": len(violations), "loc": total_loc},
            violations=violations[:50],
        )

    def detect(self, codebase, config: RuleConfig) -> list[Violation] | None:
        found: list[Violation] = []
        measured = False
        for source in codebase.files:
            tree = parse_file(source)
            if tree is None:
                continue
            measured = True
            symbol = symbol_at(tree)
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
