"""Finds the Python files a run judges and loads them into a Codebase.

Paths are relative to the project root (``Config.root``; the judged path
when there is none). The files judged are those under the judged path, and,
when the configuration declares its tests, the test files anywhere in the
project: judging ``src/pkg`` still sees the tests that speak for it.
"""

from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path

from .config import Config
from .models import Codebase, SourceFile, guessed_test

DEFAULT_IGNORE_DIRS = {
    ".venv",
    "venv",
    ".git",
    "build",
    "dist",
    "__pycache__",
    ".mypy_cache",
    ".pytest_cache",
    ".ruff_cache",
    ".tox",
    "node_modules",
    ".eggs",
    ".moses",
    "site-packages",
}


def _is_ignored_dir(name: str) -> bool:
    if name in DEFAULT_IGNORE_DIRS:
        return True
    return name.endswith(".egg-info")


# --- globs --------------------------------------------------------------------
#
# The dialect of `source`, `tests` and `exclude`, as in .gitignore: `*` and `?`
# stay within one path segment, `**` spans any number of them (none
# included), and `[...]` is a character class. A glob with a `/` matches from
# the project root; one without matches a file or directory name at any
# depth. A glob that matches a directory matches every file below it.


def _segment(glob: str) -> str:
    regex, i = "", 0
    while i < len(glob):
        char = glob[i]
        if char == "*":
            regex += "[^/]*"
        elif char == "?":
            regex += "[^/]"
        elif char == "[" and (end := glob.find("]", i + 2)) != -1:
            body = glob[i + 1 : end]
            regex += "[" + ("^" + body[1:] if body.startswith("!") else body).replace("\\", "\\\\") + "]"
            i = end
        else:
            regex += re.escape(char)
        i += 1
    return regex


@lru_cache(maxsize=None)
def _compiled(glob: str) -> re.Pattern:
    glob = glob.removeprefix("./").rstrip("/")
    segments = glob.split("/")
    regex = "" if len(segments) > 1 else "(?:.*/)?"
    for index, segment in enumerate(segments):
        last = index == len(segments) - 1
        if segment == "**":
            regex += ".*" if last else "(?:.*/)?"
        else:
            regex += _segment(segment) + ("" if last else "/")
    return re.compile(regex)


def matches(relpath: str, globs: list[str] | tuple[str, ...]) -> bool:
    """Whether ``relpath`` (``/``-separated, from the project root), or a
    directory above it, matches any of ``globs``."""
    parts = relpath.split("/")
    candidates = ["/".join(parts[:end]) for end in range(len(parts), 0, -1)]
    return any(_compiled(glob).fullmatch(path) for glob in globs for path in candidates)


# --- listing ------------------------------------------------------------------


def _python_files(root: Path, start: Path) -> list[Path]:
    """Every ``*.py`` under ``start``, outside ignored directories, sorted."""
    found = []
    for path in start.rglob("*.py"):
        if not any(_is_ignored_dir(part) for part in path.relative_to(root).parts[:-1]):
            found.append(path)
    return sorted(found)


def load_codebase(path: str | Path, config: Config | None = None) -> Codebase:
    """Load the files judged at ``path`` under ``config`` into a Codebase.

    A file under ``path`` is a test when it matches the declared ``tests``
    (the guess from its path, when none are declared), and is judged as
    source when it matches ``source`` (every file, when none is declared).
    With ``tests`` declared, the matching test files outside ``path`` join
    the Codebase too. A file that cannot be read is listed in
    ``Codebase.skipped``, not loaded."""
    config = config or Config()
    judged = Path(path).resolve()
    root = (config.root or (judged.parent if judged.is_file() else judged)).resolve()
    if not judged.is_relative_to(root):
        raise ValueError(f"the judged path {judged} lies outside the project root {root}")
    declared = config.tests is not None
    if judged.is_file():
        candidates = [judged]
    else:
        candidates = _python_files(root, root if declared else judged)

    files: list[SourceFile] = []
    skipped: list[dict] = []
    for candidate in candidates:
        if candidate.suffix != ".py":
            continue
        relpath = candidate.relative_to(root).as_posix()
        test = matches(relpath, config.tests) if declared else guessed_test(relpath)
        inside = candidate.is_relative_to(judged)
        if not (inside or test) or matches(relpath, config.excludes):
            continue
        if not test and config.source and not matches(relpath, config.source):
            continue
        try:
            text = candidate.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            skipped.append({"file": relpath, "reason": "not UTF-8"})
            continue
        except OSError as error:
            skipped.append({"file": relpath, "reason": f"unreadable: {error.strerror or error}"})
            continue
        files.append(SourceFile(path=candidate, relpath=relpath, text=text, test=test))

    return Codebase(root=root, files=files, skipped=skipped)
