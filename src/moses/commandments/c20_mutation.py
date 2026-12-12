"""Commandment 20 — Mutation kill rate.

Runs only under ``--deep`` (the engine skips it otherwise). Shells out to
mutmut in the Codebase's root: ``mutmut run``, then ``mutmut junitxml``,
whose report holds a testcase per mutant with its file and line, and a
``failure`` when the mutant survived. Each surviving mutant is a Violation,
reason ``surviving_mutant``, whose Span is the statement on the mutated line
(the line alone when no statement owns it, as for a decorator or an
``else:``): code the tests run but do not check. The symbol is the
innermost function around it, the detail ``mutated_line``. ``None`` when
mutmut is not installed or made no mutant.
"""

from __future__ import annotations

import shutil
import subprocess
import xml.etree.ElementTree as ElementTree
from dataclasses import dataclass
from pathlib import PurePosixPath

from ..models import SourceFile, Violation
from ._ast_helpers import iter_functions, statement_lines
from .base import Commandment

NUMBER = 20
NAME = "Mutation kill rate"


@dataclass(frozen=True)
class RuleConfig:
    pass


def _mutmut(binary: str, root, *args: str, timeout: int) -> str:
    try:
        done = subprocess.run(
            [binary, *args], cwd=str(root), capture_output=True, text=True, timeout=timeout
        )
    except (OSError, subprocess.SubprocessError) as error:
        raise RuntimeError(f"mutmut {args[0]} failed: {error}") from error
    return done.stdout


def surviving_mutants(report: str) -> list[tuple[str, int]]:
    """(file, line) of every mutant that survived, from a ``mutmut junitxml``
    report. Raises ``ValueError`` when ``report`` is not one."""
    try:
        root = ElementTree.fromstring(report)
    except ElementTree.ParseError as error:
        raise ValueError(f"not a mutmut junitxml report: {error}") from error
    return [
        (PurePosixPath(case.get("file", "")).as_posix().removeprefix("./"), int(case.get("line", 0)))
        for case in root.iter("testcase")
        if case.find("failure") is not None
    ]


def mutant_count(report: str) -> int:
    return sum(1 for _case in ElementTree.fromstring(report).iter("testcase"))


def _statement_span(source: SourceFile, line: int) -> tuple[int, int]:
    """The statements whose own lines hold ``line``; the line alone when none
    does (a decorator, an ``else:``)."""
    touching = [(first, last) for first, last in statement_lines(source) if first <= line <= last]
    if not touching:
        return line, line
    return min(first for first, _ in touching), max(last for _, last in touching)


def _enclosing_symbol(functions, source: SourceFile, line: int) -> str:
    inside = [
        f
        for f in functions
        if f.file is source and f.lineno <= line <= (f.node.end_lineno or f.lineno)
    ]
    innermost = max(inside, key=lambda f: f.lineno, default=None)
    return "" if innermost is None else innermost.qualname or innermost.name


class MutationKillRate(Commandment):
    number = NUMBER
    name = NAME
    RuleConfig = RuleConfig

    def detect(self, codebase, config: RuleConfig) -> list[Violation] | None:
        binary = shutil.which("mutmut")
        if binary is None:
            return None
        _mutmut(binary, codebase.root, "run", timeout=1800)
        report = _mutmut(binary, codebase.root, "junitxml", timeout=60)
        survivors = surviving_mutants(report)
        if not survivors and mutant_count(report) == 0:
            return None
        files = {f.relpath: f for f in codebase.files}
        functions = list(iter_functions(codebase))
        found = []
        for relpath, line in survivors:
            source = files.get(relpath)
            if source is None or line < 1:
                continue
            first, last = _statement_span(source, line)
            found.append(
                Violation(
                    commandment=NUMBER,
                    reason="surviving_mutant",
                    file=relpath,
                    line=first,
                    end_line=last,
                    symbol=_enclosing_symbol(functions, source, line),
                    detail={"mutated_line": line},
                )
            )
        return found

