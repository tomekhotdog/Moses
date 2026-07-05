"""C30 pattern parsimony: penalise over-engineering (lone abstractions, tiny classes)."""

from __future__ import annotations

from pathlib import Path

from moses.commandments.c30_pattern_parsimony import PatternParsimony, RuleConfig
from moses.models import Codebase, SourceFile


def _cb(text: str) -> Codebase:
    return Codebase(root=Path("."), files=[SourceFile(path=Path("m.py"), relpath="m.py", text=text)])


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


def test_over_engineered_scores_low():
    r = PatternParsimony().evaluate(_cb(OVER_ENGINEERED), RuleConfig())
    assert r.status == "measured"
    assert r.score_contribution < 30
    assert any(v["reason"] == "lone_abstraction" for v in r.violations)
    assert any(v["reason"] == "tiny_class" for v in r.violations)


def test_good_code_not_penalised():
    r = PatternParsimony().evaluate(_cb(GOOD), RuleConfig())
    assert r.status == "measured"
    assert r.violations == []
    assert r.score_contribution == 100.0


def test_functional_code_not_measured():
    r = PatternParsimony().evaluate(_cb("def f(x: int) -> int:\n    return x + 1\n"), RuleConfig())
    assert r.status == "not_measured"


def test_abstraction_with_two_impls_not_lone():
    r = PatternParsimony().evaluate(_cb(JUSTIFIED_ABSTRACTION), RuleConfig())
    assert all(v["function"] != "Base" for v in r.violations)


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
    # shape — the indirection is load-bearing, not YAGNI (TinyType/TinyClass
    # treaty, extended 2026-07-03).
    r = PatternParsimony().evaluate(_cb(STRATEGY_IMPLEMENTERS), RuleConfig())
    assert r.violations == []
    assert r.score_contribution == 100.0


def test_used_abstraction_is_not_tiny():
    # An ABC's job is to be method-light; it is judged by loneliness only.
    r = PatternParsimony().evaluate(_cb(STRATEGY_IMPLEMENTERS), RuleConfig())
    assert all(v["function"] != "Rule" for v in r.violations)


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
    r = PatternParsimony().evaluate(_cb(PROTOCOL_IMPLEMENTER), RuleConfig())
    assert r.violations == []


def test_standalone_one_method_class_is_still_tiny():
    snippet = "class Doer:\n    def do(self): return 1\n"
    r = PatternParsimony().evaluate(_cb(snippet), RuleConfig())
    assert [v["reason"] for v in r.violations] == ["tiny_class"]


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
    r = PatternParsimony().evaluate(_cb(DIP_REFACTOR), RuleConfig())
    assert not any(v["reason"] == "lone_abstraction" for v in r.violations)


def test_unreferenced_lone_abstraction_still_flagged():
    # Speculation (never used in any signature) is still charged.
    snippet = DIP_REFACTOR.replace("store: Store", "store")
    r = PatternParsimony().evaluate(_cb(snippet), RuleConfig())
    assert any(v["reason"] == "lone_abstraction" for v in r.violations)
