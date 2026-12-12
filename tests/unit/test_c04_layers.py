"""C4 layers add abstraction: flag delegation-wrapper classes."""

from __future__ import annotations

from pathlib import Path

from moses.commandments.c04_layers import Layers, RuleConfig
from moses.models import Codebase, SourceFile


def _cb(text: str) -> Codebase:
    return Codebase(root=Path("."), files=[SourceFile(path=Path("m.py"), relpath="m.py", text=text)])


WRAPPER = '''
class Store:
    def __init__(self, backend):
        self.backend = backend
    def read(self, k): return self.backend.read(k)
    def write(self, k, v): return self.backend.write(k, v)
    def delete(self, k): return self.backend.delete(k)
'''

ADAPTER = '''
class Adapter:
    def __init__(self, backend):
        self.backend = backend
    def get(self, k): return self.backend.fetch(k)
    def put(self, k, v): return self.backend.store(k, v)
    def remove(self, k): return self.backend.erase(k)
'''

REAL = '''
class Grid:
    def __init__(self, cells):
        self.cells = cells
    def width(self): return len(self.cells[0])
    def neighbours(self, p): return [p]
    def at(self, p): return self.cells[p]
'''


def _found(text: str):
    return Layers().detect(_cb(text), RuleConfig())


def test_delegation_wrapper_flagged():
    assert [(v.symbol, v.reason) for v in _found(WRAPPER)] == [("Store", "delegation_wrapper")]


def test_adapter_that_transforms_not_flagged():
    assert _found(ADAPTER) == []


def test_real_class_not_flagged():
    assert _found(REAL) == []


def test_no_classes_not_measured():
    assert _found("def f(x):\n    return x\n") is None
