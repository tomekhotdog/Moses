"""C30 pattern parsimony: over-engineering (lone abstractions); the TinyClass
shape is pinned in test_c28_c29_c30_detect.py."""

from __future__ import annotations

from pathlib import Path

from moses.commandments.c30_pattern_parsimony import PatternParsimony, RuleConfig
from moses.models import Codebase, SourceFile


def _cb(text: str) -> Codebase:
    return Codebase(root=Path("."), files=[SourceFile(path=Path("m.py"), relpath="m.py", text=text)])


def _found(text: str):
    return PatternParsimony().detect(_cb(text), RuleConfig())


def _flagged(text: str) -> list[tuple[str, str]]:
    return [(v.reason, v.symbol) for v in _found(text) or []]


OVER_ENGINEERED = '''
from abc import ABC, abstractmethod

class Strategy(ABC):
    @abstractmethod
    def run(self): ...

class OneStrat(Strategy):
    def run(self): return 1

class Helper1:
    def go(self): return 1

class Helper2:
    def go(self): return 2
'''

GOOD = '''
from dataclasses import dataclass

@dataclass
class Point:
    x: int
    y: int

class Grid:
    def __init__(self, cells):
        self.cells = cells
    def width(self): return len(self.cells[0])
    def height(self): return len(self.cells)
    def at(self, p): return self.cells[p.y][p.x]
'''

JUSTIFIED_ABSTRACTION = '''
from abc import ABC, abstractmethod

class Base(ABC):
    @abstractmethod
    def a(self): ...
    @abstractmethod
    def b(self): ...

class ImplOne(Base):
    def a(self): return 1
    def b(self): return 2
    def c(self): return 3

class ImplTwo(Base):
    def a(self): return 4
    def b(self): return 5
    def d(self): return 6
'''


def test_a_lone_abstraction_is_flagged():
    assert ("lone_abstraction", "Strategy") in _flagged(OVER_ENGINEERED)


def test_good_code_not_penalised():
    assert _flagged(GOOD) == []


def test_functional_code_not_measured():
    assert _found("def f(x: int) -> int:\n    return x + 1\n") is None


def test_abstraction_with_two_impls_not_lone():
    assert all(symbol != "Base" for _reason, symbol in _flagged(JUSTIFIED_ABSTRACTION))


STRATEGY_IMPLEMENTERS = '''
from abc import ABC, abstractmethod

class Rule(ABC):
    @abstractmethod
    def run(self): ...

class RuleA(Rule):
    def run(self): return 1

class RuleB(Rule):
    def run(self): return 2
'''


def test_contract_implementers_are_not_tiny():
    # One-method classes implementing an in-codebase ABC are the Strategy
    # shape — the indirection is load-bearing, not YAGNI.
    assert _flagged(STRATEGY_IMPLEMENTERS) == []


PROTOCOL_IMPLEMENTER = '''
from typing import Protocol

class Renderer(Protocol):
    def render(self) -> str: ...

class HtmlRenderer(Renderer):
    def render(self) -> str: return "<p>"

class TextRenderer(Renderer):
    def render(self) -> str: return "p"
'''


def test_protocol_implementers_are_not_tiny():
    assert _flagged(PROTOCOL_IMPLEMENTER) == []


DIP_REFACTOR = '''
from abc import ABC, abstractmethod

class Store(ABC):
    @abstractmethod
    def get(self, k): ...
    @abstractmethod
    def put(self, k, v): ...

class SqlStore(Store):
    def get(self, k): return 1
    def put(self, k, v): pass
    def vacuum(self): pass

def handler(store: Store):
    return store.get(1)
'''


def test_annotated_lone_abstraction_is_not_flagged():
    # The C28/C30 treaty: extracting an interface to fix a concrete_dependency
    # yields a single-implementer ABC that is USED (param-annotated) — DIP in
    # action, not YAGNI. Charging it would make the two rules oscillate.
    assert not any(reason == "lone_abstraction" for reason, _symbol in _flagged(DIP_REFACTOR))


def test_unreferenced_lone_abstraction_still_flagged():
    # Speculation (never used in any signature) is still charged.
    snippet = DIP_REFACTOR.replace("store: Store", "store")
    assert ("lone_abstraction", "Store") in _flagged(snippet)
