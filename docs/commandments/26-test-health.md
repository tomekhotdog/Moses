# Commandment 26: Test health

## Summary
Does a test speak for the code? #26 flags each source module no asserting test reaches and each test that asserts nothing. Its **Violations** feed the Tests **Tablet**, whose population is the source statements, so more tests of a tested module never make an untested one weigh less. A test-free codebase is **measured with every module flagged** and scores 0, never `not_measured` — zero tests must never grade well (spec invariant 6).

The testing canon is unanimous that untested code is unverified code: Beck's *Test-Driven Development* makes the test the executable specification of behaviour, and a suite earns that role only if it reaches the source and actually asserts outcomes. A test that executes code but asserts nothing can never fail, so it specifies nothing.

## Target Shape
Every module of the source reached by a test that asserts an outcome; one behaviour per test; every test function makes at least one real assertion (`assert`, `self.assert*`, `pytest.raises`, or an asserting helper of the tests).

## Violation Shape
- `untested_module` — a source module no asserting test reaches; the Span is the whole module. A test reaches a module when:
  - it imports it (also inside test functions and fixtures, and by `importlib.import_module("literal")`; not under `if TYPE_CHECKING:`);
  - it takes a name from a module that has it, re-export by re-export, from that module: `from pkg import f`, where `pkg/__init__.py` has `from .mid import f` and `mid.py` has `from .core import f`, reaches `pkg`, `mid` and `core`;
  - the module's only importer is reached. A module only one module of the source imports at run time is that module's helper (a router wired into the app factory, a core behind one facade), as a function only one function uses folds into it under #12. Package `__init__` files do not count as importers: `import pkg` tests the package and nothing it gathers. A module two modules import stays flagged until a test reaches it on its own.
- `no_assertions` — a test function that executes code without asserting anything; it can only fail by crashing. A test file whose tests all assert nothing reaches nothing.

## Anti Patterns
- Assert-free smoke tests that only check nothing raised.
- A source module shared by several callers that no test reaches on its own.

## How to Fix
Write a pytest test that imports the flagged module (or the one module that uses it) and asserts an outcome of its behaviour; give every assert-free test a real assertion about an outcome (return value, state change, or raised exception) — or delete it if there is nothing to assert. A module already exercised through its only importer needs no direct test of its own.

## Known limits
- One asserting smoke test of an application clears every module only the application imports, and a test of `assert True` that imports every module clears them all: accepted residuals, pinned in `tests/unit/test_adversarial_gaming.py`. #20 Mutation (with `--deep`) is the backstop.
- A module that source code reaches only by taking a name through a package (`from pkg import f` outside the tests) has no importer but the package's `__init__`, so it does not fold.
- Modules loaded by dotted strings read as untested.

## Interactions
Strong assertions here raise the mutation kill rate (#20), the opt-in deep check that assertions actually catch bugs; import-time side effects (#7) make code harder to test at all.
