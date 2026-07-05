"""C28 program to interfaces: depend on contracts you define, not concretions."""

from __future__ import annotations

from pathlib import Path

from moses.commandments.c28_program_to_interfaces import ProgramToInterfaces, RuleConfig
from moses.models import Codebase, SourceFile


def _cb(files: dict[str, str]) -> Codebase:
    return Codebase(
        root=Path("."),
        files=[SourceFile(path=Path(rel), relpath=rel, text=text) for rel, text in files.items()],
    )


CONCRETE_DEP = '''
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

def handler(store: SqlStore):
    return store.get(1)
'''

DATA_CONCEPT = '''
from dataclasses import dataclass
from typing import Protocol

class Notifier(Protocol):
    def send(self, msg): ...

@dataclass
class Order:
    total: int

def process(order: Order):
    return order.total
'''

NO_CONTRACTS = '''
class Repo:
    def get(self, k): return 1
    def put(self, k, v): pass

def handler(repo: Repo):
    return repo.get(1)
'''

CONTRACTS_UNUSED = '''
from abc import ABC, abstractmethod

class Store(ABC):
    @abstractmethod
    def get(self, k): ...

def handler(store, limit: int):
    return store.get(1)
'''


def test_concrete_param_flagged():
    r = ProgramToInterfaces().evaluate(_cb({"src/m.py": CONCRETE_DEP}), RuleConfig())
    assert r.status == "measured"
    assert len(r.violations) == 1
    v = r.violations[0]
    assert v["reason"] == "concrete_dependency"
    assert v["annotation"] == "SqlStore"


def test_contract_param_clean():
    snippet = CONCRETE_DEP.replace("def handler(store: SqlStore):", "def handler(store: Store):")
    r = ProgramToInterfaces().evaluate(_cb({"src/m.py": snippet}), RuleConfig())
    assert r.status == "measured"
    assert r.violations == []
    assert r.score_contribution == 100.0


def test_data_concept_param_not_flagged():
    r = ProgramToInterfaces().evaluate(_cb({"src/m.py": DATA_CONCEPT}), RuleConfig())
    assert r.status == "measured"  # Notifier contract makes the rule measure
    assert r.violations == []  # TinyTypes stay rewarded, never flagged


def test_no_contracts_not_measured():
    r = ProgramToInterfaces().evaluate(_cb({"src/m.py": NO_CONTRACTS}), RuleConfig())
    assert r.status == "not_measured"


def test_no_annotated_class_params_not_measured():
    r = ProgramToInterfaces().evaluate(_cb({"src/m.py": CONTRACTS_UNUSED}), RuleConfig())
    assert r.status == "not_measured"
