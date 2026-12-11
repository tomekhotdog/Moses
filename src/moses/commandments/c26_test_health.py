"""Commandment 26 — Test health.

A test-free codebase must never grade well: zero tests is MEASURED with score
0, never not_measured (spec invariant 6). Score blends the test/source
non-blank-LOC ratio (saturating at full_credit_ratio) with assertion density
across test functions. Metric: the ratio.

Score v3 (``detect``) flags what no test speaks for, over every statement of
the Codebase, tests included:

- ``untested_module``: a source module that no test imports; the Span is the
  module, since no test speaks for any statement of it. A test imports a
  module when one of its imports reaches it (inside test functions and
  fixtures too, and ``importlib.import_module("literal")``; not under ``if
  TYPE_CHECKING:``), or when it takes from a package a name that the
  package's ``__init__`` imports from that module, by name or by ``*``:
  ``from requests import Session``, or ``requests.Session`` after ``import
  requests``, tests ``requests.sessions``. One hop only: a name the
  ``__init__`` has from a module that has it from a third is charged to the
  second, and importing the top package tests nothing but it. A package ``__init__`` of imports and
  ``__all__`` alone, ``__main__.py`` and ``conftest.py`` have nothing to
  test, unless the Codebase has no test at all: then every module is
  flagged and the share is 1.0 (design invariant 6).
- ``no_assertions``: a test (a function whose name starts with ``test``, at
  the top of a test file or in a class there, not a fixture) with no
  ``assert``, no call to an ``assert*`` function or method, to
  ``raises``/``warns`` or ``pytest.fail``/``self.fail``, and no call to a
  helper the test files define that is named ``check*`` or asserts (in its
  body or through another such helper); the Span is the test. With
  ``check*`` helpers alone, 8 of flask's 10 and 259 of django's 615
  assertion-free tests asserted through ``common_test(app)`` and the like.

What is flagged and may be argued with: a smoke test that asserts only that
nothing raised, and a module tested only through a module that imports it.
What is missed: helpers are matched by name, so a test calling a function
that shares its name with an asserting helper elsewhere in the tests counts
as asserting.
A test of ``assert True`` that imports every module clears them all: the
padding residual of ``evaluate``, pinned in ``test_adversarial_gaming.py``.
"""

from __future__ import annotations

import ast
from dataclasses import dataclass

from ..models import CommandmentResult, Violation
from ._ast_helpers import (
    clamp,
    decorator_names,
    is_string_statement,
    iter_functions,
    parse_file,
    statement_lines,
)
from ._import_graph import absolute_module, is_package_file, rooted_imports, rooted_modules
from .base import Commandment

NUMBER = 26
NAME = "Test health"


@dataclass(frozen=True)
class RuleConfig:
    full_credit_ratio: float = 0.5   # test LOC / source LOC at which the ratio signal saturates
    ratio_weight: float = 0.7
    assert_weight: float = 0.3
    asserts_per_test_budget: float = 1.0


def _assert_count(node: ast.AST) -> int:
    """assert statements, unittest-style self.assert*(...), and pytest.raises.

    The ``.raises`` match is unqualified (any ``obj.raises(...)`` counts) —
    resolving the call's origin isn't worth import tracking here."""
    count = 0
    for n in ast.walk(node):
        if isinstance(n, ast.Assert):
            count += 1
        elif isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute):
            if n.func.attr.startswith("assert") or n.func.attr == "raises":
                count += 1
    return count


# --- Score v3 -------------------------------------------------------------

_DEFS = (ast.FunctionDef, ast.AsyncFunctionDef)
_NOTHING_TO_TEST = frozenset({"__main__.py", "conftest.py"})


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
    for node in ast.walk(function):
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
        for node in ast.walk(tree):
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


def _imported_names(module: str, source, tree: ast.Module, listed, known: set[str]):
    """What one test file imports: the modules it reaches, and the (module,
    name) pairs it takes from them, by ``from m import name`` or as
    ``m.name`` after binding ``m`` by an import."""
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
            origin = absolute_module(node, module, is_package_file(source))
            for alias in node.names:
                if origin is None or alias.name == "*":
                    continue
                full = f"{origin}.{alias.name}" if origin else alias.name
                if full in known:
                    bound[alias.asname or alias.name] = full
                elif origin in known:
                    taken.add((origin, alias.name))
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute):
            parts = _attribute_chain(node)
            if parts and parts[0] in bound:
                parts = bound[parts[0]].split(".") + parts[1:]
                stop = _longest_module(parts, known)
                if stop and stop < len(parts):
                    taken.add((".".join(parts[:stop]), parts[stop]))
        elif isinstance(node, ast.Call) and _callee(node)[1] == "import_module" and node.args:
            first = node.args[0]
            if isinstance(first, ast.Constant) and isinstance(first.value, str):
                stop = _longest_module(first.value.split("."), known)
                if stop:
                    reached.add(".".join(first.value.split(".")[:stop]))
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


def _handed_on(module: str, listed, modules: dict) -> dict[str, str]:
    """The names a package's ``__init__`` imports from modules of the
    Codebase, each with the module it has it from."""
    known = set(modules)
    names: dict[str, str] = {}
    for node, _targets in listed:
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.asname and alias.name in known:
                    names.setdefault(alias.asname, alias.name)
            continue
        origin = absolute_module(node, module, True)
        for alias in node.names:
            if alias.name == "*" and origin in known:
                for name in _star_exports(parse_file(modules[origin])):
                    names.setdefault(name, origin)
            if origin is None or alias.name == "*":
                continue
            full = f"{origin}.{alias.name}"
            owner = full if full in known else origin if origin in known else None
            if owner:
                names.setdefault(alias.asname or alias.name, owner)
    return names


def _tested(modules: dict, imports: dict, idle: set[str]) -> set[str]:
    """The modules the test files import, directly or by one hop of
    re-export through a package's ``__init__``. A test file in ``idle`` has
    tests and none of them asserts: it runs what it imports but checks
    nothing, so its imports speak for nothing. A test file without tests
    (``conftest.py``, helpers) serves the tests that use it, and counts."""
    known = set(modules)
    tested: set[str] = set()
    taken: set[tuple[str, str]] = set()
    for name, source in modules.items():
        tree = parse_file(source) if source.is_test and source.relpath not in idle else None
        if tree is not None:
            reached, names = _imported_names(name, source, tree, imports[name], known)
            tested |= reached
            taken |= names
    packages = {name for name, source in modules.items() if is_package_file(source)}
    handed_on = {package: _handed_on(package, imports[package], modules) for package in packages}
    for package, name in taken:
        owner = handed_on.get(package, {}).get(name)
        if owner:
            tested.add(owner)
    return tested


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
    modules = rooted_modules(codebase)
    tested = _tested(modules, rooted_imports(codebase), idle) if has_tests else set()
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

    def evaluate(self, codebase, config: RuleConfig) -> CommandmentResult:
        sources = [f for f in codebase.files if not f.is_test]
        tests = [f for f in codebase.files if f.is_test]
        if not sources and not tests:
            return self.not_measured()

        src_loc = sum(f.non_blank_loc for f in sources)
        test_loc = sum(f.non_blank_loc for f in tests)
        # A tests-only tree (src_loc == 0) gets full ratio credit: there is no
        # untested source to penalise, and unlike zero-tests this degeneracy
        # cannot reward deleting code (the other rules still judge what's left).
        ratio = test_loc / src_loc if src_loc else 1.0
        s_ratio = clamp(100.0 * min(1.0, ratio / config.full_credit_ratio))

        # Accepted residual: both signals can be padded (junk test LOC,
        # tautological `assert True` loops). Deterministic AST analysis cannot
        # judge assertion *meaning*; the LLM Judge in the calibration corpus is
        # the backstop, as for C7's aliasing gap. Pinned in
        # test_adversarial_gaming.py.
        violations = []
        assert_counts = []
        for f in iter_functions(codebase):
            # Test function = pytest's own discovery convention (name prefix in
            # a test file). Known approximation: `testify_*` helpers and nested
            # `test_*` defs are counted; fixtures are not excluded.
            if not f.file.is_test or not f.name.startswith("test"):
                continue
            n = _assert_count(f.node)
            assert_counts.append(n)
            if n == 0:
                violations.append(
                    {"file": f.file.relpath, "line": f.lineno,
                     "function": f.qualname or f.name, "reason": "no_assertions"}
                )
        if assert_counts:
            density = sum(assert_counts) / len(assert_counts)
            s_assert = clamp(100.0 * min(1.0, density / config.asserts_per_test_budget))
        else:
            s_assert = 0.0

        score = clamp(config.ratio_weight * s_ratio + config.assert_weight * s_assert)

        return CommandmentResult(
            number=NUMBER,
            name=NAME,
            metric=round(ratio, 3),
            score_contribution=score,
            status="measured",
            detail={"test_loc": test_loc, "source_loc": src_loc,
                    "test_functions": len(assert_counts),
                    "s_ratio": round(s_ratio, 2), "s_assert": round(s_assert, 2)},
            violations=violations[:50],
        )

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
