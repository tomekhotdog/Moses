"""Core domain models for Moses.

Canonical PascalCase terms: Commandment, Tablet, Score, Grade, Metric,
FlaggedShare, Normalisation, Verdict, Hotspot, Codebase, Violation, Span,
Fingerprint.
"""

from __future__ import annotations

import hashlib
import io
import re
import tokenize
from collections import Counter
from dataclasses import dataclass, field, replace
from functools import cached_property
from pathlib import Path


_NEWLINE = re.compile(r"\r\n|\r|\n")


@dataclass(frozen=True)
class Comment:
    """One ``#`` comment of a source file."""

    line: int
    column: int
    text: str  # as written, from the ``#``
    own_line: bool  # nothing else is on its line


def guessed_test(relpath: str) -> bool:
    """Whether a file is a test, guessed from its path: ``test_*.py``,
    ``*_test.py``, ``conftest.py``, or anything under a ``tests`` or ``test``
    directory. It misclassifies library code such as ``django/test``; a
    repository that declares its tests (``[tool.moses] tests``) is not
    guessed at."""
    parts = Path(relpath).parts
    name = parts[-1] if parts else ""
    if name.startswith("test_") or name.endswith("_test.py") or name == "conftest.py":
        return True
    return "tests" in parts or "test" in parts


@dataclass
class SourceFile:
    """A single Python source file loaded into the Codebase. ``test`` says
    whether it is a test, as the loader decided; ``None`` leaves it to the
    guess from its path."""

    path: Path
    relpath: str
    text: str
    test: bool | None = None

    @property
    def loc(self) -> int:
        """Total physical lines."""
        return self.text.count("\n") + (1 if self.text and not self.text.endswith("\n") else 0)

    @property
    def non_blank_loc(self) -> int:
        return len(self.non_blank_lines)

    @property
    def is_test(self) -> bool:
        return guessed_test(self.relpath) if self.test is None else self.test

    @cached_property
    def non_blank_lines(self) -> frozenset[int]:
        """1-based numbers of the lines that are not blank, numbered as the
        parser numbers them: ``str.splitlines`` also breaks on form feeds and
        Unicode separators, which would shift every Span after one."""
        lines = _NEWLINE.split(self.text)
        return frozenset(number for number, line in enumerate(lines, start=1) if line.strip())


    @cached_property
    def comments(self) -> tuple[Comment, ...]:
        """Every comment, in line order, read from the token stream so that a
        ``#`` inside a string is not one. Empty when the file cannot be
        tokenised."""
        try:
            tokens = list(tokenize.generate_tokens(io.StringIO(self.text).readline))
        except (tokenize.TokenError, SyntaxError):
            return ()
        return tuple(
            Comment(
                line=token.start[0],
                column=token.start[1],
                text=token.string,
                own_line=not token.line[: token.start[1]].strip(),
            )
            for token in tokens
            if token.type == tokenize.COMMENT
        )

    @cached_property
    def comment_lines(self) -> tuple[int, ...]:
        """The lines that hold a comment and nothing else, in order."""
        return tuple(comment.line for comment in self.comments if comment.own_line)


@dataclass
class Codebase:
    """A loaded source tree. ``skipped`` lists the files the loader could not
    read or found generated, each with its reason; ``excluded_count`` counts
    the files an exclusion left out; ``discovery`` says how the files were
    found. ``unjudged`` holds the relpaths of every Python file found and
    left out: it exists, so an import of it reaches it, not its package.
    ``set_aside_tests`` holds the test files a source view (``without_tests``)
    left out: evidence a rule may read (who refers to a name), never part
    of its population."""

    root: Path
    files: list[SourceFile] = field(default_factory=list)
    skipped: list[dict] = field(default_factory=list)
    excluded_count: int = 0
    discovery: dict = field(default_factory=dict)
    unjudged: list[str] = field(default_factory=list)
    set_aside_tests: list[SourceFile] = field(default_factory=list)

    @property
    def total_loc(self) -> int:
        return sum(f.loc for f in self.files)

    @property
    def non_blank_loc(self) -> int:
        return sum(f.non_blank_loc for f in self.files)

    def source_files(self, include_tests: bool = True) -> list[SourceFile]:
        if include_tests:
            return list(self.files)
        return [f for f in self.files if not f.is_test]

    def without_tests(self) -> "Codebase":
        """The same tree minus test files: the population of every source Tablet."""
        return Codebase(
            root=self.root,
            files=[f for f in self.files if not f.is_test],
            unjudged=self.unjudged,
            set_aside_tests=[*self.set_aside_tests, *(f for f in self.files if f.is_test)],
        )


@dataclass(frozen=True)
class Violation:
    """One located breach of a Commandment. ``line``..``end_line`` is its Span:
    the unit the detector judged (a line, a function, a class, a module).
    ``detail`` is diagnostic only: it takes no part in equality or hashing.

    ``column``, when given, says the Span is one statement: the one beginning
    at ``line`` and ``column``. Lines alone cannot tell apart the statements
    that share one (``if ready: send()``), and a smell of one of them must not
    flag the other."""

    commandment: int
    reason: str
    file: str
    line: int
    end_line: int
    symbol: str = ""
    detail: dict = field(default_factory=dict, compare=False)
    fingerprint: str = ""
    suppressed: bool = False
    column: int | None = field(default=None, compare=False)

    def __post_init__(self) -> None:
        if not 1 <= self.line <= self.end_line:
            raise ValueError(
                f"Span must run forward from line 1 or later: #{self.commandment} "
                f"{self.file}:{self.line}-{self.end_line}"
            )
        if self.column is not None and self.column < 0:
            raise ValueError(f"A column counts from 0: #{self.commandment} {self.file}:{self.line}")

    def to_dict(self) -> dict:
        return {
            "commandment": self.commandment,
            "reason": self.reason,
            "file": self.file,
            "line": self.line,
            "end_line": self.end_line,
            "symbol": self.symbol,
            "detail": self.detail,
            "fingerprint": self.fingerprint,
            "suppressed": self.suppressed,
        } | ({} if self.column is None else {"column": self.column})

    @classmethod
    def from_dict(cls, data: dict) -> "Violation":
        """The Violation ``to_dict`` wrote."""
        return cls(
            commandment=data["commandment"],
            reason=data["reason"],
            file=data["file"],
            line=data["line"],
            end_line=data["end_line"],
            symbol=data.get("symbol", ""),
            detail=data.get("detail", {}),
            fingerprint=data.get("fingerprint", ""),
            suppressed=data.get("suppressed", False),
            column=data.get("column"),
        )


def fingerprinted(violations: list[Violation]) -> list[Violation]:
    """Stamp each Violation with a Fingerprint that survives line shifts: the
    hash of (Commandment, reason, file, symbol) and the Violation's ordinal
    among those sharing that key, in line order.

    Returns the Violations in (file, line) order, not input order. Fingerprints
    identify the Violations of one key as a multiset: fixing one of three leaves
    the Fingerprints of the first two, whichever of the three was fixed.
    """
    seen: Counter = Counter()
    stamped = []
    for v in sorted(violations, key=lambda v: (v.file, v.line, v.end_line, v.commandment, v.reason)):
        key = (v.commandment, v.reason, v.file, v.symbol)
        ordinal = seen[key]
        seen[key] += 1
        digest = hashlib.sha1("\x1f".join(map(str, (*key, ordinal))).encode("utf-8")).hexdigest()
        stamped.append(replace(v, fingerprint=digest[:16]))
    return stamped


@dataclass(frozen=True)
class FunctionMass:
    """One weighted member of a by-mass population: a function, together with
    any helpers folded into it. ``lines`` holds the ``def`` line of each member;
    it is flagged when any of them lies inside a Violation's Span."""

    file: str
    lines: tuple[int, ...]
    mass: float


@dataclass
class TabletResult:
    """One Tablet's outcome: its FlaggedShare, its score, and a row per
    Commandment that ran (number, name, status, flagged_share, score,
    violation_count, suppressed_count, and error when it raised).

    ``strict_score`` is the score with suppressed Violations counted.
    ``population`` is what the FlaggedShare divides: ``unit`` (statements,
    or FunctionMass for Complexity), ``size`` and ``flagged``, so that a
    share that fell because code was added can be told from one that fell
    because code was fixed. ``file_shares`` holds each file's part of the
    FlaggedShare: what the Hotspots rank; it is not saved."""

    name: str
    status: str = "not_measured"
    flagged_share: float | None = None
    score: float | None = None
    commandments: list[dict] = field(default_factory=list)
    file_shares: dict[str, float] = field(default_factory=dict, repr=False)
    strict_score: float | None = None
    population: dict | None = None

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "status": self.status,
            "flagged_share": None if self.flagged_share is None else round(self.flagged_share, 4),
            "score": None if self.score is None else round(self.score, 2),
            "strict_score": None if self.strict_score is None else round(self.strict_score, 2),
            "population": self.population,
            "commandments": self.commandments,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "TabletResult":
        """The Tablet ``to_dict`` wrote, without its ``file_shares``."""
        return cls(
            name=data["name"],
            status=data["status"],
            flagged_share=data.get("flagged_share"),
            score=data.get("score"),
            commandments=list(data.get("commandments", [])),
            strict_score=data.get("strict_score"),
            population=data.get("population"),
        )


SCHEMA_VERSION = 2


def _no_suppressions() -> dict:
    return {"errors": [], "stale": [], "count": 0}


@dataclass
class Verdict:
    """The full result of judging a Codebase. ``score`` and ``grade`` are
    ``None`` when no Tablet could be measured: no score is better than a
    perfect one computed from nothing.

    ``score`` leaves suppressed Violations out; ``strict_score`` is the same
    computation with them counted, so it is never above ``score``.
    ``suppressions`` reports the ``# moses: ignore`` comments: ``errors``
    (file, line, text, reason), ``stale`` (file, line, commandments) and
    ``count``, the Violations suppressed."""

    score: float | None
    grade: str | None
    tablets: list[TabletResult] = field(default_factory=list)
    violations: list[Violation] = field(default_factory=list)
    hotspots: list[dict] = field(default_factory=list)
    skipped_files: list[dict] = field(default_factory=list)
    overview: dict = field(default_factory=dict)
    meta: dict = field(default_factory=dict)
    schema_version: int = SCHEMA_VERSION
    strict_score: float | None = None
    suppressions: dict = field(default_factory=_no_suppressions)

    @property
    def commandments(self) -> list[dict]:
        """Every Commandment row of every Tablet, by number, each naming its
        Tablet: per-rule data for readers that do not think in Tablets."""
        rows = [{"tablet": t.name} | row for t in self.tablets for row in t.commandments]
        return sorted(rows, key=lambda row: row["number"])

    def to_dict(self) -> dict:
        return {
            "schema_version": self.schema_version,
            "score": None if self.score is None else round(self.score, 2),
            "strict_score": None if self.strict_score is None else round(self.strict_score, 2),
            "grade": self.grade,
            "tablets": [t.to_dict() for t in self.tablets],
            "commandments": self.commandments,
            "violations": [v.to_dict() for v in self.violations],
            "suppressions": self.suppressions,
            "hotspots": self.hotspots,
            "skipped_files": self.skipped_files,
            "overview": self.overview,
            "meta": self.meta,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "Verdict":
        """The Verdict ``to_dict`` wrote (a saved ``--json``). Scores come
        back rounded as they were saved, and Tablets without the per-file
        parts the Hotspots were ranked from. A Verdict of another schema
        version is refused: its fields do not mean what this Moses means."""
        if not isinstance(data, dict):
            raise ValueError(f"a Verdict is a JSON object, not {type(data).__name__}")
        version = data.get("schema_version")
        if version != SCHEMA_VERSION:
            raise ValueError(
                f"cannot read a Verdict of schema_version {version!r}: this Moses reads "
                f"schema_version {SCHEMA_VERSION}; judge the code again with it"
            )
        return cls(
            score=data.get("score"),
            grade=data.get("grade"),
            tablets=[TabletResult.from_dict(t) for t in data.get("tablets", [])],
            violations=[Violation.from_dict(v) for v in data.get("violations", [])],
            hotspots=list(data.get("hotspots", [])),
            skipped_files=list(data.get("skipped_files", [])),
            overview=dict(data.get("overview", {})),
            meta=dict(data.get("meta", {})),
            strict_score=data.get("strict_score"),
            suppressions=dict(data.get("suppressions") or _no_suppressions()),
        )


# Grade thresholds: A >= 80, B >= 65, C >= 50, D >= 35, E >= 20, F < 20
_GRADE_THRESHOLDS = [
    (80.0, "A"),
    (65.0, "B"),
    (50.0, "C"),
    (35.0, "D"),
    (20.0, "E"),
]


def grade_for(score: float) -> str:
    """Map a Score in [0, 100] to a Grade letter A-F."""
    for threshold, letter in _GRADE_THRESHOLDS:
        if score >= threshold:
            return letter
    return "F"
