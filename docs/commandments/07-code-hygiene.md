# Commandment 7: Code hygiene

## Summary
Housekeeping violations per kLOC across non-test files. Five deterministic detectors, each tagging its findings with a reason: missing public docstrings, resources opened outside `with`, work executed at import time, imports nothing references, and dangerous constructs. Curve: `100 − slope × violations_per_kloc`.

Everyday hygiene is what makes a codebase trustworthy: PEP 257 makes docstrings the contract of every public function and class, Slatkin's *Effective Python* shows why context managers and immutable defaults prevent whole bug classes, and McConnell treats this kind of routine housekeeping as the cheapest defect prevention there is. None of it requires judgment — which is exactly why a deterministic oracle can police it.

## Target Shape
Module-level public functions and classes documented; every `open()` (and lock `acquire()`) inside a `with` block; module top level limited to imports, definitions, constants, and guards; every import used; no `eval`/`exec`, `shell=True`, or mutable default arguments.

## Violation Shape
- `missing_docstring` — a module-level public function/class with no docstring (private modules and TinyType-family classes — dataclass/Enum/NamedTuple/Protocol/Exception — are exempt).
- `resource_unsafe` — an `open(...)` call or `.acquire()` lock call not used as a `with` context manager, so cleanup depends on the garbage collector.
- `import_side_effect` — a module-level statement that runs work at import time (anything beyond imports, defs, assignments, asserts, docstrings, and the `__name__`/`TYPE_CHECKING`/try-import idioms).
- `unused_import` — an imported name never referenced (skipped for `__init__.py`, star-import files, and `__future__` directives).
- `dangerous_construct` — `eval`/`exec` (including `builtins.eval`), `shell=True`, or a mutable default argument.

## Anti Patterns
- `print()` or I/O at module top level.
- A mutable default like `def f(x, acc=[])` silently shared across calls.
- `open(path).read()` leaving the file handle to the GC.

## How to Fix
Write a one-line docstring stating what the function/class is for; wrap resource acquisition in `with`; move import-time work into a function (or behind `if __name__ == "__main__":`); delete dead imports; replace `eval`/`exec` and `shell=True` with explicit code and argument lists, and mutable defaults with `None` plus an in-body default.

## Interactions
Import-time effects also hurt testability (#26); docstrings complement meaningful names (#9); deleting dead imports narrows coupling (#2).

---
*Weight 2 · PEP 257; Effective Python; McConnell · implemented*
