"""Commandment 34 — Comments earn their place.

A comment costs the reader a line; it has to say something the code does not.
Four patterns, each spanning the comment's line:

- ``restates_code``: a one-line comment directly above a statement that only
  names what the statement names (``# increment the counter`` over
  ``counter += 1``).
- ``banner``: a rule of punctuation opening or closing a comment, used to
  split a file into sections.
- ``todo_debris``: ``TODO``, ``FIXME``, ``XXX`` or ``HACK`` left in the code.
- ``unexplained_suppression``: a bare ``# noqa`` or ``# type: ignore``, with
  or without codes, that does not say why the checker is wrong here. Other
  directives (``pragma``, ``pyright``, ``nosec``) are not judged.

A comment restates when it narrates (it has a verb such as "set" or "return")
and, narration and small words aside, every word it has left is one of the
statement's own names. A comment that gives a reason brings a word the code
does not have; a comment made only of nouns is a label for what follows.

``todo_debris`` and ``unexplained_suppression`` are found in any comment,
trailing ones included; ``banner`` and ``restates_code`` only in a comment
on a line of its own. The Tablet hands this rule the Codebase without its
tests. ``None`` when no file parses.
"""

from __future__ import annotations

import ast
import re
from dataclasses import dataclass

from ..models import Comment, Violation
from ._ast_helpers import parse_file, symbol_at, walk
from .base import Commandment

NUMBER = 34
NAME = "Comments earn their place"

_DEBRIS = re.compile(r"\b(TODO|FIXME|XXX|HACK)\b")
_RULE = r"[-=#*~_]{4,}"
_BANNER = re.compile(rf"^{_RULE}|{_RULE}$")  # a rule opens or closes the comment
_DIRECTIVE = r"(?:noqa(?:\s*:\s*[A-Z]+[0-9]*(?:\s*,\s*[A-Z]+[0-9]*)*)?|type:\s*ignore(?:\[[^\]]*\])?)"
_ONLY_SUPPRESSES = re.compile(rf"^#\s*{_DIRECTIVE}(?:\s*#\s*{_DIRECTIVE})*\s*$", re.IGNORECASE)
_WORD = re.compile(r"[A-Za-z]+")
_CAMEL = re.compile(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+")
_COMPOUND_BLOCKS = frozenset({"body", "orelse", "finalbody", "handlers", "cases"})

# Words that carry no information of their own in a comment.
_SMALL = frozenset(
    "a an the to of for in on at by as and or if is are be it its this that these those "
    "we our you your with from into over each every all any then now here there so "
    "new some up out also just first next".split()
)
# What any statement of its kind does. A comment has to narrate to restate:
# one made only of nouns is a label for what follows.
_VERBS = frozenset(
    "add adds append appends assign assigns build builds call calls check checks close "
    "closes compute computes convert converts create creates declare declares define "
    "defines delete deletes do does ensure ensures execute executes fetch fetches find "
    "finds get gets handle handles import imports increment increments init initialise "
    "initialises initialize initializes instantiate instantiates iterate iterates load "
    "loads log logs loop loops make makes open opens parse parses perform performs "
    "print prints process processes raise raises read reads remove removes return "
    "returns run runs save saves send sends set sets setup start starts store stores "
    "update updates use uses using validate validates write writes".split()
)
# Nouns that name the kind of thing, not the thing.
_KINDS = frozenset(
    "class function method variable variables value values object instance result "
    "results list dict loop".split()
)
MAX_RESTATING_WORDS = 8


@dataclass(frozen=True)
class RuleConfig:
    pass


def _stem(word: str) -> str:
    return word[:-1] if len(word) > 3 and word.endswith("s") else word


def _identifier_words(statement: ast.stmt) -> set[str]:
    """The words in the names a statement uses; for a compound statement, in
    its header only."""
    words: set[str] = set()
    pending: list[ast.AST] = [statement]
    while pending:
        node = pending.pop()
        for field, value in ast.iter_fields(node):
            if node is statement and field in _COMPOUND_BLOCKS:
                continue
            for item in value if isinstance(value, list) else [value]:
                if isinstance(item, ast.AST):
                    pending.append(item)
                elif isinstance(item, str) and not isinstance(node, ast.Constant):
                    # names only: the words inside a string literal are data
                    words.update(_stem(w.lower()) for w in _CAMEL.findall(item))
    return words


def _restates(comment: Comment, statement: ast.stmt) -> bool:
    words = [w.lower() for w in _WORD.findall(comment.text)]
    if not words or len(words) > MAX_RESTATING_WORDS:
        return False
    if "not" in words or not _VERBS.intersection(words):
        return False  # a prohibition, or a label
    content = {_stem(w) for w in words if w not in _SMALL | _VERBS | _KINDS}
    return bool(content) and content <= _identifier_words(statement)


def _first_lines(tree: ast.Module) -> dict[int, ast.stmt]:
    """Each statement by the line it starts on (a decorated definition starts
    at its first decorator)."""
    starts: dict[int, ast.stmt] = {}
    for node in walk(tree):
        if isinstance(node, ast.stmt):
            decorators = getattr(node, "decorator_list", [])
            starts.setdefault(min([node.lineno, *(d.lineno for d in decorators)]), node)
    return starts


def _reasons(comments: tuple[Comment, ...], tree: ast.Module) -> list[tuple[str, Comment]]:
    starts = _first_lines(tree)
    own_lines = {c.line for c in comments if c.own_line}
    found = []
    for comment in comments:
        if _ONLY_SUPPRESSES.match(comment.text):
            found.append(("unexplained_suppression", comment))
        elif _DEBRIS.search(comment.text):
            found.append(("todo_debris", comment))
        elif not comment.own_line:
            continue
        elif _BANNER.search(comment.text[1:].strip()):
            found.append(("banner", comment))
        elif comment.line - 1 not in own_lines and comment.line + 1 in starts:
            # a comment of one line, directly above a statement
            if _restates(comment, starts[comment.line + 1]):
                found.append(("restates_code", comment))
    return found


class CommentsEarnTheirPlace(Commandment):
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
            enclosing = symbol_at(source)
            found.extend(
                Violation(
                    commandment=NUMBER,
                    reason=reason,
                    file=source.relpath,
                    line=comment.line,
                    end_line=comment.line,
                    symbol=enclosing(comment.line, comment.column),
                )
                for reason, comment in _reasons(source.comments, tree)
            )
        return found if measured else None
