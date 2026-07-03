"""Adversarial regression tests: disguises that must NOT evade the referee."""

from __future__ import annotations

import pytest

from moses.commandments.c03_pass_through import PassThrough, RuleConfig as C3Config
from moses.commandments.c04_layers import Layers, RuleConfig as C4Config
from moses.loader import load_codebase


@pytest.fixture
def codebase_from_snippet(tmp_path):
    def _load(snippet: str):
        (tmp_path / "mod.py").write_text(snippet)
        return load_codebase(tmp_path)

    return _load


ASYNC_PASS_THROUGH = '''
class Facade:
    def __init__(self, inner):
        self._inner = inner

    async def fetch(self, key):
        return await self._inner.fetch(key)
'''


def test_c03_counts_async_pass_through(codebase_from_snippet):
    cb = codebase_from_snippet(ASYNC_PASS_THROUGH)
    result = PassThrough().evaluate(cb, C3Config())
    assert result.detail["pass_through"] == 1


ASYNC_WRAPPER = '''
class Wrapper:
    def __init__(self, store):
        self._store = store

    async def get(self, k):
        return await self._store.get(k)

    async def put(self, k, v):
        return await self._store.put(k, v)

    async def delete(self, k):
        return await self._store.delete(k)
'''


def test_c04_counts_async_delegation_wrapper(codebase_from_snippet):
    cb = codebase_from_snippet(ASYNC_WRAPPER)
    result = Layers().evaluate(cb, C4Config())
    assert result.detail["wrappers"] == 1
