"""Adversarial regression tests: disguises that must NOT evade the referee."""

from __future__ import annotations

import ast

import pytest

from moses.commandments.c03_pass_through import PassThrough, RuleConfig as C3Config
from moses.commandments.c04_layers import Layers, RuleConfig as C4Config
from moses.commandments.c05_pull_complexity_down import PullComplexityDown, RuleConfig as C5Config
from moses.commandments.c12_cognitive_complexity import cognitive_complexity
from moses.commandments.c14_shallow_nesting import _max_depth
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


CLASSES_ONLY = '''
class Service:
    def handle(self, request, context, options, flags):
        return request
'''


def test_c05_measures_methods_not_just_top_level_functions(codebase_from_snippet):
    cb = codebase_from_snippet(CLASSES_ONLY)
    result = PullComplexityDown().evaluate(cb, C5Config())
    assert result.status == "measured"          # was not_measured before the fix
    assert result.detail["function_count"] == 1


MATCH_HEAVY = '''
def dispatch(cmd):
    match cmd:
        case "a":
            return 1
        case "b":
            return 2
        case _:
            return 0
'''


def test_c12_match_adds_cognitive_complexity():
    fn = ast.parse(MATCH_HEAVY).body[0]
    assert cognitive_complexity(fn) >= 1     # was 0 before the fix


def test_c14_match_adds_nesting_depth():
    fn = ast.parse(MATCH_HEAVY).body[0]
    assert _max_depth(fn) >= 1               # was 0 before the fix


EXCEPT_STAR = '''
def risky():
    try:
        pass
    except* ValueError:
        pass
'''


def test_c12_except_star_adds_complexity():
    fn = ast.parse(EXCEPT_STAR).body[0]
    assert cognitive_complexity(fn) >= 1


def test_c14_except_star_adds_nesting_depth():
    fn = ast.parse(EXCEPT_STAR).body[0]
    assert _max_depth(fn) >= 1
