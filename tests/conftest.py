"""Shared test fixtures."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from moses.loader import load_codebase
from moses.models import Codebase

FIXTURES = Path(__file__).parent / "fixtures"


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
