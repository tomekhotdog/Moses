"""Walks a source tree and loads Python files into a Codebase."""

from __future__ import annotations

import fnmatch
from pathlib import Path, PurePosixPath

from .models import Codebase, SourceFile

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


def _matches_exclude(relpath: str, excludes: list[str]) -> bool:
    for pattern in excludes:
        if fnmatch.fnmatch(relpath, pattern) or fnmatch.fnmatch(Path(relpath).name, pattern):
            return True
        # Also match if any path segment matches a directory-style glob.
        if fnmatch.fnmatch(relpath, pattern.rstrip("/") + "/*"):
            return True
    return False


def _included(include: list[str]) -> list[str]:
    """The ``include`` entries as relative directories; one that is absolute
    or climbs out of the root is refused, since it would load files the
    caller did not mean to judge."""
    for entry in include:
        path = PurePosixPath(entry)
        if not entry or path.is_absolute() or ".." in path.parts:
            raise ValueError(f"include must name a directory inside the root: {entry!r}")
    return include


def _python_files(root_path: Path, starts: list[Path]) -> list[Path]:
    """Every ``*.py`` under ``starts``, outside ignored directories, sorted."""
    found: set[Path] = set()
    for start in starts:
        for path in start.rglob("*.py"):
            parts = path.relative_to(root_path).parts
            if not any(_is_ignored_dir(p) for p in parts[:-1]):
                found.add(path)
    return sorted(found)


def load_codebase(
    root: str | Path, excludes: list[str] | None = None, include: list[str] | None = None
) -> Codebase:
    """Load all non-ignored ``*.py`` files under ``root`` into a Codebase.

    With ``include``, only the files under those directories of ``root`` are
    loaded (a repository's package and its tests); relpaths stay relative to
    ``root``, so that imports resolve as they do from the repository. A file
    that cannot be read is listed in ``Codebase.skipped``, not loaded."""
    root_path = Path(root).resolve()
    excludes = excludes or []
    files: list[SourceFile] = []
    skipped: list[dict] = []

    if root_path.is_file():
        candidates = [root_path]
        base = root_path.parent
    else:
        base = root_path
        starts = [root_path] if include is None else [root_path / e for e in _included(include)]
        candidates = _python_files(root_path, starts)

    for path in candidates:
        if path.suffix != ".py":
            continue
        try:
            relpath = str(path.relative_to(base))
        except ValueError:
            relpath = path.name
        if _matches_exclude(relpath, excludes):
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            skipped.append({"file": relpath, "reason": "not UTF-8"})
            continue
        except OSError as error:
            skipped.append({"file": relpath, "reason": f"unreadable: {error.strerror or error}"})
            continue
        files.append(SourceFile(path=path, relpath=relpath, text=text))

    return Codebase(root=root_path, files=files, skipped=skipped)
