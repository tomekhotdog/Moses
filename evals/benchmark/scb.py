"""Read every Benchmark checkout with SlopCodeBench's ``scb-check``: the
independent measure the ValiditySuite's Convergent check holds Moses against.

    python -m evals.benchmark.scb [--jobs N]

Reads the checkouts ``evals.benchmark.build`` fetched (it fetches none), each
at its pinned commit, on the same tree the source Tablets judge (``path``).
Writes ``evals/benchmark/scb.json``: per repository the fields Convergent
compares, and every repository that could not be read, with why. scb-check's
stderr is kept per repository under ``.cache/scb/``. scb-check runs from an
empty directory, never inside a checkout, and only parses what it reads.
Exit code 1 from scb-check means it found something, not that it failed.

scb-check reads what the source Tablets judge and nothing else. Moses'
own discovery of the checkout (the loader call the build makes) says which
files those are; a configuration of ours excludes every other file under
``path`` that scb-check would parse: tests (saleor holds 1754 of its 4385
files), migrations, vendored and generated files, files that do not parse,
and other languages (26 of the 80 packages ship other code, one a bundled
frontend of 441 minified scripts). Each reading records how many files
Moses judged and how many scb-check read. scb-check skips some directories
by name whatever its configuration (``build``, ``env``...): files Moses
judges there are missing from its reading.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from time import perf_counter

from moses.commandments._ast_helpers import parse_file
from moses.loader import load_codebase

from .build import CACHE_DIR, HERE, Repo, _head, _untrusted_git, declared, load_repos

TOOL = "scb-check==0.2.0"
FIELDS = ("erosion", "cog_erosion", "clone_loc", "total_loc", "files_scanned")
SCB_FILE = HERE / "scb.json"
TIMEOUT = 3600  # seconds; the largest checkout takes minutes
# Every suffix scb-check 0.2.0 parses (``DEFAULT_EXTENSION_LANGUAGES``).
SCB_SUFFIXES = frozenset(
    (".c++", ".cc", ".cpp", ".cxx", ".hh", ".hpp", ".hxx", ".hs", ".js", ".mjs", ".cjs", ".py", ".pyw", ".rs",
     ".ts", ".zig")
)  # fmt: skip
_ANSI = re.compile(r"\x1b\[[0-9;]*m")


def _last_line(text: str) -> str:
    lines = [line for line in _ANSI.sub("", text).splitlines() if line.strip()]
    return lines[-1].strip() if lines else "nothing on stderr"


def _reading(repo: Repo, stdout: str) -> dict:
    """The fields Convergent compares, and the commit they were read on.
    Raises ``ValueError`` or ``KeyError`` on output that is not a report."""
    report = json.loads(stdout)
    values = {name: report[name] for name in FIELDS}
    rounded = {name: round(value, 6) if isinstance(value, float) else value for name, value in values.items()}
    return {"sha": repo.sha, "path": repo.path, **rounded}


def judged_source(repo: Repo, checkout: Path) -> set[Path]:
    """The files of ``repo`` the source Tablets judge, found as the build
    finds them: under ``path``, not tests, not left out, and parsed."""
    with _untrusted_git():
        codebase = load_codebase(checkout / repo.path, declared(repo, checkout))
    return {f.path for f in codebase.files if not f.is_test and parse_file(f) is not None}


def _literal(path: Path) -> str:
    """``path`` as an scb-check pattern matching only itself: absolute (it
    matches patterns against the absolute path of a file outside its
    configuration's directory) without the leading ``/``, and with glob
    characters escaped."""
    return re.sub(r"([*?[])", r"[\1]", path.as_posix().lstrip("/"))


def exclusions(target: Path, judged: set[Path]) -> list[str]:
    """Patterns for every file under ``target`` that scb-check would parse
    and Moses does not judge: a directory that holds no judged file as one
    pattern, any other file by its path. ``target`` and ``judged`` are
    absolute and resolved."""
    keep = {directory for path in judged for directory in path.parents}
    patterns = []
    for directory, subdirectories, names in os.walk(target):
        here = Path(directory)
        patterns.extend(f"{_literal(here / name)}/**" for name in subdirectories if here / name not in keep)
        subdirectories[:] = sorted(name for name in subdirectories if here / name in keep)
        patterns.extend(
            _literal(here / name)
            for name in sorted(names)
            if Path(name).suffix.lower() in SCB_SUFFIXES and here / name not in judged
        )
    return patterns


def _judged_only(scratch: Path, repo: Repo, patterns: list[str]) -> Path:
    """Our configuration for one run: given with ``--config``, so scb-check
    reads no configuration of the checkout's own."""
    config = scratch / f"{repo.name}.scb-check.toml"
    config.write_text(f"exclude = {json.dumps(patterns)}\n", encoding="utf-8")
    return config


def read(repo: Repo, cache: Path, scratch: Path, runner=subprocess.run) -> tuple[dict | None, str | None]:
    """(reading, None), or (None, why) when ``repo`` could not be read."""
    checkout = cache / repo.name
    target = checkout / repo.path
    if not target.is_dir():
        return None, f"no checkout of {repo.name}/{repo.path}: run evals.benchmark.build first"
    if _head(checkout) != repo.sha:
        return None, f"the checkout is not at the pinned commit {repo.sha}"
    judged = judged_source(repo, checkout.resolve())
    config = _judged_only(scratch, repo, exclusions(target.resolve(), judged))
    try:
        done = runner(
            ["uvx", "--from", TOOL, "scb-check", "check", str(target), "--output-format", "json", "--config", str(config)],
            cwd=scratch,
            capture_output=True,
            text=True,
            timeout=TIMEOUT,
        )
    except subprocess.TimeoutExpired:
        return None, f"timed out after {TIMEOUT} s"
    errors = cache / "scb" / f"{repo.name}.err"
    errors.parent.mkdir(parents=True, exist_ok=True)
    errors.write_text(done.stderr, encoding="utf-8")
    if done.returncode not in (0, 1):
        return None, f"exit {done.returncode}: {_last_line(done.stderr)}"
    try:
        return _reading(repo, done.stdout) | {"judged_files": len(judged)}, None
    except (ValueError, KeyError, TypeError) as error:
        return None, f"unreadable output ({type(error).__name__}: {error})"


def read_all(repos: list[Repo], cache: Path = CACHE_DIR, *, jobs: int = 4, runner=subprocess.run) -> dict:
    """The table ``scb.json`` holds: readings and failures by repository, in
    listed order, and the tool that took them."""
    # Every git the loader runs is hardened for the whole run: each thread's
    # own `_untrusted_git` then restores the hardened values, never the
    # user's, while another thread is still listing a checkout.
    with _untrusted_git(), tempfile.TemporaryDirectory() as scratch, ThreadPoolExecutor(max_workers=jobs) as pool:
        outcomes = list(pool.map(lambda repo: read(repo, cache, Path(scratch), runner), repos))
    return {
        "tool": TOOL,
        "reads": "the files Moses judges as source under each path",
        "repositories": {repo.name: reading for repo, (reading, _) in zip(repos, outcomes) if reading},
        "failures": {repo.name: error for repo, (_, error) in zip(repos, outcomes) if error},
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--jobs", type=int, default=4, help="repositories read at once")
    args = parser.parse_args(argv)
    started = perf_counter()
    table = read_all(load_repos(), jobs=args.jobs)
    SCB_FILE.write_text(json.dumps(table, indent=2) + "\n", encoding="utf-8")
    print(f"read {len(table['repositories'])}, failed {len(table['failures'])} in {perf_counter() - started:.0f} s")
    for name, error in table["failures"].items():
        print(f"FAILED {name}: {error}")
    print(f"wrote {SCB_FILE}")
    return 1 if table["failures"] else 0


if __name__ == "__main__":
    sys.exit(main())
