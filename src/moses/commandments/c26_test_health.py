"""Commandment 26 — Test health.

Flags what no test speaks for. The rule sees the whole Codebase, tests
included; the Tests Tablet shares its Spans over the source statements, so
a Violation in a test file is reported and weighs nothing. A test-free
Codebase must never grade well: zero tests is measured, with every module
flagged, never ``not_measured`` (spec invariant 6). ``None`` only for a
Codebase with no file.

- ``untested_module``: a source module that no asserting test reaches; the
  Span is the module, from line 1 to the end of its last statement, since no
  test speaks for any statement of it. A test reaches a module when one of
  its imports does (inside test functions and fixtures too, and
  ``importlib.import_module("literal")``; not under ``if TYPE_CHECKING:``);
  when it takes from a module a name that module imports from another, by
  name or by ``*``: the name is followed, re-export by re-export (by its
  original name, cycle-safe), to the module that defines it, and every
  module on the way is reached, so ``from requests import Session``, or
  ``requests.Session`` after ``import requests``, tests
  ``requests.sessions``; and when its only importer is reached. A module
  that one source module alone imports at run time is that module's helper
  (a router wired into the app factory, a core behind one facade), as a
  helper used by one function folds into it under #12; this repeats until
  nothing changes. Package ``__init__`` files are no importers: importing a
  package tests nothing but it, and a module two modules import is reached
  only on its own. A test file whose tests all lack assertions runs what it
  imports but checks nothing, so its imports speak for nothing, nor for
  what those modules import; a test file without tests (``conftest.py``,
  helpers) serves the tests that use it, and counts. A package ``__init__``
  of imports and ``__all__`` alone, ``__main__.py`` and ``conftest.py`` have
  nothing to test, unless the Codebase has no test at all: then every
  module is flagged and the share is 1.0 (design invariant 6).
- ``no_assertions``: a test (a function whose name starts with ``test``, at
  the top of a test file or in a class there, not a fixture) with no
  ``assert``, no call to an ``assert*`` function or method, to
  ``raises``/``warns`` or ``pytest.fail``/``self.fail``, and no call to a
  helper the test files define that is named ``check*`` or asserts (in its
  body or through another such helper); the Span is the whole test, the
  symbol its qualified name. With ``check*`` helpers alone, 8 of flask's 10
  and 259 of django's 615 assertion-free tests asserted through
  ``common_test(app)`` and the like.

What is flagged and may be argued with: a smoke test that asserts only that
nothing raised, and a module several modules import, tested only through one
of them. What is missed: helpers are matched by name, so a test calling a
function that shares its name with an asserting helper elsewhere in the
tests counts as asserting; a module that source code reaches only by taking
a name through a package has no importer but the ``__init__``, and does not
fold. Accepted residuals, pinned in ``test_adversarial_gaming.py``: a test
of ``assert True`` that imports every module clears them all, and one
asserting smoke test of an application clears every module only the
application imports.
"""

from __future__ import annotations

import ast
from collections.abc import Callable
from dataclasses import dataclass

from ..models import Violation
from ._ast_helpers import decorator_names, is_string_statement, parse_file, statement_lines, walk
from ._import_graph import ModuleNames, is_package_file, rooted_imports
from .base import Commandment

NUMBER = 26
NAME = "Test health"


@dataclass(frozen=True)
class RuleConfig:
    pass


_DEFS = (ast.FunctionDef, ast.AsyncFunctionDef)
_NOTHING_TO_TEST = frozenset({"__main__.py", "conftest.py"})
# Where a module has a name from: (the rooted module, the name there), the
# name ``None`` when it is that module itself (``from pkg import sub``).
ReExport = tuple[str, str | None]


def _tests_of(tree: ast.Module) -> list[tuple[str, ast.FunctionDef | ast.AsyncFunctionDef]]:
    """(qualified name, node) of each test pytest would collect from ``tree``:
    functions named ``test*`` at its top or in its classes, fixtures aside."""
    found = []
    pending: list[tuple[ast.AST, str]] = [(tree, "")]
    while pending:
        node, prefix = pending.pop()
        for child in getattr(node, "body", ()):
            if isinstance(child, ast.ClassDef):
                pending.append((child, f"{prefix}{child.name}."))
            elif (
                isinstance(child, _DEFS)
                and child.name.startswith("test")
                and "fixture" not in decorator_names(child)
            ):
                found.append((f"{prefix}{child.name}", child))
    return sorted(found, key=lambda item: item[1].lineno)


def _callee(call: ast.Call) -> tuple[str, str]:
    """(what it is called on, its name): ``("self", "assertEqual")``,
    ``("", "check_result")``; empty strings for anything else."""
    func = call.func
    if isinstance(func, ast.Name):
        return "", func.id
    if isinstance(func, ast.Attribute):
        owner = func.value.id if isinstance(func.value, ast.Name) else ""
        return owner, func.attr
    return "", ""


def _assertion_and_calls(function: ast.AST) -> tuple[bool, set[str]]:
    """Whether ``function`` asserts by itself, and the names it calls."""
    called: set[str] = set()
    for node in walk(function):
        if isinstance(node, ast.Assert):
            return True, called
        if isinstance(node, ast.Call):
            owner, name = _callee(node)
            if (
                name.startswith("assert")
                or name in ("raises", "warns")
                or (name == "fail" and owner in ("self", "pytest"))
            ):
                return True, called
            called.add(name)
    return False, called


def _asserting_helpers(trees) -> set[str]:
    """The names of the functions of the test files through which a test
    asserts: named ``check*``, or asserting in their body, or calling such a
    function. By name, wherever in the test files it is defined."""
    calls: dict[str, set[str]] = {}
    found: set[str] = set()
    for tree in trees:
        for node in walk(tree):
            if isinstance(node, _DEFS):
                asserts, called = _assertion_and_calls(node)
                if asserts or node.name.startswith("check"):
                    found.add(node.name)
                else:
                    calls.setdefault(node.name, set()).update(called)
    grown = True
    while grown:
        more = {name for name, called in calls.items() if name not in found and called & found}
        found |= more
        grown = bool(more)
    return found


def _asserts(test: ast.AST, helpers: set[str]) -> bool:
    asserts, called = _assertion_and_calls(test)
    return asserts or bool(called & helpers)


def _has_nothing_to_test(source, tree: ast.Module) -> bool:
    """``__main__.py``, ``conftest.py``, and a package ``__init__`` of imports
    and ``__all__`` alone."""
    name = source.relpath.replace("\\", "/").rpartition("/")[2]
    if name in _NOTHING_TO_TEST:
        return True
    if not is_package_file(source):
        return False
    for statement in tree.body:
        if isinstance(statement, (ast.Import, ast.ImportFrom)) or is_string_statement(statement):
            continue
        targets = (
            statement.targets if isinstance(statement, ast.Assign)
            else [statement.target] if isinstance(statement, (ast.AugAssign, ast.AnnAssign))
            else []
        )
        if not targets or any(not (isinstance(t, ast.Name) and t.id == "__all__") for t in targets):
            return False
    return True


def _longest_module(parts: list[str], known: set[str]) -> int:
    """How many of ``parts`` name the longest module of ``known``; 0 if none."""
    for stop in range(len(parts), 0, -1):
        if ".".join(parts[:stop]) in known:
            return stop
    return 0


def _attribute_chain(node: ast.Attribute) -> list[str] | None:
    parts: list[str] = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if not isinstance(node, ast.Name):
        return None
    parts.append(node.id)
    return parts[::-1]


def _imported_names(module: str, tree: ast.Module, listed, names: ModuleNames):
    """What one test file imports: the modules it reaches, and the (module,
    name) pairs it takes from them, by ``from m import name`` or as
    ``m.name`` after binding ``m`` by an import. Modules are rooted names,
    however the imports spell them."""
    known = names.spelled
    reached: set[str] = set()
    taken: set[tuple[str, str]] = set()
    bound: dict[str, str] = {}  # local name -> the module it is
    for node, targets in listed:
        reached |= targets
        if isinstance(node, ast.Import):
            for alias in node.names:
                local = alias.asname or alias.name.partition(".")[0]
                bound[local] = alias.name if alias.asname else local
        else:
            origin = names.origin(node, module)
            for alias in node.names:
                if origin is None or alias.name == "*":
                    continue
                full = f"{origin}.{alias.name}" if origin else alias.name
                if full in known:
                    bound[alias.asname or alias.name] = full
                elif origin in known:
                    taken.add((known[origin], alias.name))
    for node in walk(tree):
        if isinstance(node, ast.Attribute):
            parts = _attribute_chain(node)
            if parts and parts[0] in bound:
                parts = bound[parts[0]].split(".") + parts[1:]
                stop = _longest_module(parts, known)
                if stop and stop < len(parts):
                    taken.add((known[".".join(parts[:stop])], parts[stop]))
        elif isinstance(node, ast.Call) and _callee(node)[1] == "import_module" and node.args:
            first = node.args[0]
            if isinstance(first, ast.Constant) and isinstance(first.value, str):
                stop = _longest_module(first.value.split("."), known)
                if stop:
                    reached.add(known[".".join(first.value.split(".")[:stop])])
    return reached, taken


def _star_exports(tree: ast.Module | None) -> set[str]:
    """The names ``from module import *`` takes: those its ``__all__`` lists,
    or, without one, its public top-level names."""
    names: set[str] = set()
    for statement in tree.body if tree is not None else ():
        if isinstance(statement, (ast.Assign, ast.AugAssign)) and isinstance(statement.value, (ast.List, ast.Tuple)):
            targets = statement.targets if isinstance(statement, ast.Assign) else [statement.target]
            if any(isinstance(t, ast.Name) and t.id == "__all__" for t in targets):
                return {
                    element.value
                    for element in statement.value.elts
                    if isinstance(element, ast.Constant) and isinstance(element.value, str)
                }
        if isinstance(statement, (*_DEFS, ast.ClassDef)):
            names.add(statement.name)
        elif isinstance(statement, (ast.Assign, ast.AnnAssign)):
            targets = statement.targets if isinstance(statement, ast.Assign) else [statement.target]
            names.update(t.id for t in targets if isinstance(t, ast.Name))
        elif isinstance(statement, (ast.Import, ast.ImportFrom)):
            names.update((a.asname or a.name).partition(".")[0] for a in statement.names if a.name != "*")
    return {name for name in names if not name.startswith("_")}


def _handed_on(module: str, listed, names: ModuleNames) -> dict[str, ReExport]:
    """The names a module imports from other modules of the Codebase, each
    with the (rooted) module it has it from and the name it has there:
    ``None`` when the name is that module itself (``from pkg import sub``)."""
    known = names.spelled
    handed: dict[str, ReExport] = {}
    for node, _targets in listed:
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.asname and alias.name in known:
                    handed.setdefault(alias.asname, (known[alias.name], None))
            continue
        origin = names.origin(node, module)
        for alias in node.names:
            if alias.name == "*" and origin in known:
                for name in _star_exports(parse_file(names.modules[known[origin]])):
                    handed.setdefault(name, (known[origin], name))
            if origin is None or alias.name == "*":
                continue
            full = f"{origin}.{alias.name}"
            local = alias.asname or alias.name
            if full in known:
                handed.setdefault(local, (known[full], None))
            elif origin in known:
                handed.setdefault(local, (known[origin], alias.name))
    return handed


def _re_export_chain(
    module: str, name: str, handed_on: Callable[[str], dict[str, ReExport]]
) -> set[str]:
    """The set of modules ``name``, taken from ``module``, passes through on
    its way from the module that defines it, ``module`` and the definer
    included. ``handed_on(m)`` is ``_handed_on`` for ``m``."""
    chain = {module}
    here, current = module, name
    while current is not None:
        here, current = handed_on(here).get(current, (here, None))
        if here in chain:  # defined here, or a cycle of re-exports
            break
        chain.add(here)
    return chain


def _importers(names: ModuleNames, imports: dict) -> dict[str, set[str]]:
    """Each module, with the source modules that import it at run time.
    Package ``__init__`` files are left out: every module a package gathers
    has its ``__init__`` as importer, and importing the package must test
    nothing but the package."""
    found: dict[str, set[str]] = {}
    for importer, listed in imports.items():
        source = names.modules[importer]
        if source.is_test or is_package_file(source):
            continue
        for _node, targets in listed:
            for target in targets:
                found.setdefault(target, set()).add(importer)
    return found


def _fold_into_sole_importers(tested: set[str], names: ModuleNames, imports: dict) -> set[str]:
    """``tested`` with every module whose one importer is tested: a
    module only one module uses is that module's helper, as a function only
    one function uses folds into it (#12). Repeated until nothing changes."""
    importers = _importers(names, imports)
    tested = set(tested)
    grown = True
    while grown:
        more = {
            module
            for module, by in importers.items()
            if module not in tested and len(by) == 1 and by <= tested
        }
        tested |= more
        grown = bool(more)
    return tested


def _tested(names: ModuleNames, imports: dict, idle: set[str]) -> set[str]:
    """The modules the test files speak for: those they import; those a name
    they take passes through, re-export by re-export, to the module that
    defines it; then those whose one importer is tested. A test file in
    ``idle`` has tests and none of them asserts: it runs what it imports but
    checks nothing, so its imports speak for nothing. A test file without
    tests (``conftest.py``, helpers) serves the tests that use it, and
    counts."""
    tested: set[str] = set()
    taken: set[tuple[str, str]] = set()
    for name, source in names.modules.items():
        tree = parse_file(source) if source.is_test and source.relpath not in idle else None
        if tree is not None:
            reached, pairs = _imported_names(name, tree, imports[name], names)
            tested |= reached
            taken |= pairs
    handed: dict[str, dict[str, ReExport]] = {}

    def handed_on(module: str) -> dict[str, ReExport]:
        if module not in handed:
            handed[module] = _handed_on(module, imports[module], names)
        return handed[module]

    for module, name in sorted(taken):
        tested |= _re_export_chain(module, name, handed_on)
    return _fold_into_sole_importers(tested, names, imports)


def _assertion_free(tests, trees) -> list[Violation]:
    helpers = _asserting_helpers(trees)
    return [
        Violation(NUMBER, "no_assertions", source.relpath, node.lineno, node.end_lineno or node.lineno, symbol)
        for source, symbol, node in tests
        if not _asserts(node, helpers)
    ]


def _idle_files(tests, lazy: list[Violation]) -> set[str]:
    """Test files that have tests, none of which asserts."""
    idle = {(v.file, v.symbol) for v in lazy}
    with_tests = {source.relpath for source, _symbol, _node in tests}
    asserting = {source.relpath for source, symbol, _node in tests if (source.relpath, symbol) not in idle}
    return with_tests - asserting


def _untested_modules(codebase, has_tests: bool, idle: set[str]) -> list[Violation]:
    """Source modules no asserting test imports. Without a single test, every one."""
    names = ModuleNames(codebase)
    modules = names.modules
    tested = _tested(names, rooted_imports(codebase), idle) if has_tests else set()
    found = []
    for name, source in modules.items():
        statements = statement_lines(source) if not source.is_test else []
        if not statements or name in tested:
            continue
        if has_tests and _has_nothing_to_test(source, parse_file(source)):
            continue
        last = max(end for _start, end in statements)
        found.append(Violation(NUMBER, "untested_module", source.relpath, 1, last))
    return found


class TestHealth(Commandment):
    number = NUMBER
    name = NAME
    RuleConfig = RuleConfig

    def detect(self, codebase, config: RuleConfig) -> list[Violation] | None:
        if not codebase.files:
            return None
        trees = {
            source.relpath: tree
            for source in codebase.files
            if source.is_test and (tree := parse_file(source)) is not None
        }
        tests = [
            (source, symbol, node)
            for source in codebase.files
            if source.relpath in trees
            for symbol, node in _tests_of(trees[source.relpath])
        ]
        lazy = _assertion_free(tests, trees.values())
        found = lazy + _untested_modules(codebase, bool(tests), _idle_files(tests, lazy))
        return sorted(found, key=lambda v: (v.file, v.line))
