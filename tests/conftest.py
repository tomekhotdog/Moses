"""Shared test fixtures."""

from __future__ import annotations

import os
import textwrap
from pathlib import Path

import pytest

from moses.loader import load_codebase
from moses.models import Codebase, SourceFile

FIXTURES = Path(__file__).parent / "fixtures"

# Fixtures are projects Moses judges, some with test suites of their own
# (`fixtures/service/tests`): their tests run in their own project, not here.
collect_ignore_glob = ["fixtures/*"]


@pytest.fixture
def bad_codebase() -> Codebase:
    return load_codebase(FIXTURES / "bad_example")


@pytest.fixture
def good_codebase() -> Codebase:
    return load_codebase(FIXTURES / "good_example")


@pytest.fixture
def fixtures_dir() -> Path:
    return FIXTURES


SRC = Path(__file__).parent.parent / "src"


@pytest.fixture(autouse=True, scope="session")
def _subprocesses_import_the_working_tree():
    """Subprocesses spawned by tests (the harness, ``python -m moses``) must
    import the same source tree the in-process tests do, whatever is or is not
    installed in the environment."""
    previous = os.environ.get("PYTHONPATH")
    os.environ["PYTHONPATH"] = str(SRC) + (os.pathsep + previous if previous else "")
    yield
    if previous is None:
        os.environ.pop("PYTHONPATH", None)
    else:
        os.environ["PYTHONPATH"] = previous


@pytest.fixture
def make_codebase(tmp_path):
    """Build a Codebase from ``{relpath: source}``; sources are dedented."""

    def _make(files: dict[str, str]) -> Codebase:
        sources = []
        for relpath, text in files.items():
            body = textwrap.dedent(text).lstrip("\n")
            path = tmp_path / relpath
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(body, encoding="utf-8")
            sources.append(SourceFile(path=path, relpath=relpath, text=body))
        return Codebase(root=tmp_path, files=sources)

    return _make
