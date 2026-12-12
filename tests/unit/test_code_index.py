"""CodeIndex: one parse and one structural index per SourceFile, shared by
every Commandment. It is only a speed-up: each answer must be the one the
walks it replaces gave, node for node and in the same order, or the
Benchmark's FlaggedShares (judged with those walks) stop describing what
Moses measures. The oracles below are the walks as they were."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from moses import code_index as code_index_module
from moses.code_index import CodeIndex, children, code_index, walk
from moses.models import SourceFile

ROOT = Path(__file__).parent.parent.parent
CORPUS = sorted([*(ROOT / "tests/fixtures").rglob("*.py"), *(ROOT / "src/moses").rglob("*.py")])


def _source(path: Path) -> SourceFile:
    return SourceFile(path=path, relpath=path.relative_to(ROOT).as_posix(), text=path.read_text(encoding="utf-8"))


def _old_functions(tree: ast.Module) -> list[tuple[str, ast.AST]]:
    """``iter_functions`` as it walked before the index."""
    found = []
    pending: list[tuple[ast.AST, str]] = [(tree, "")]
    while pending:
        node, prefix = pending.pop()
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            found.append((f"{prefix}{node.name}", node))
            prefix = f"{prefix}{node.name}."
        elif isinstance(node, ast.ClassDef):
            prefix = f"{prefix}{node.name}."
        pending.extend((child, prefix) for child in reversed(list(ast.iter_child_nodes(node))))
    return found


def _old_symbols(tree: ast.Module) -> list[tuple[str, ast.AST]]:
    """``walk_with_symbol`` as it walked before the index."""
    scopes = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
    found = []
    pending: list[tuple[str, ast.AST]] = [("", tree)]
    while pending:
        symbol, node = pending.pop()
        for child in ast.iter_child_nodes(node):
            inner = symbol
            if isinstance(child, scopes):
                inner = f"{symbol}.{child.name}" if symbol else child.name
            found.append((inner, child))
            pending.append((inner, child))
    return found


def _ids(nodes) -> list[int]:
    return [id(node) for node in nodes]


@pytest.mark.parametrize("path", CORPUS, ids=lambda p: p.relative_to(ROOT).as_posix())
def test_the_index_answers_as_the_walks_it_replaces(path):
    # A different order changes which of two equal candidates a detector keeps
    # (a ``setdefault``, a ``min``): same nodes is not enough, same order is.
    index = code_index(_source(path))
    tree = index.tree
    assert tree is not None
    assert _ids(index.nodes) == _ids(ast.walk(tree))
    for node in index.nodes:
        assert _ids(children(node)) == _ids(ast.iter_child_nodes(node))
    for function in index.of_type(ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef):
        assert _ids(walk(function)) == _ids(ast.walk(function))
    assert [(f.qualname, id(f.node)) for f in index.functions] == [
        (name, id(node)) for name, node in _old_functions(tree)
    ]
    assert [(symbol, id(node)) for symbol, node in index.symbols] == [
        (symbol, id(node)) for symbol, node in _old_symbols(tree)
    ]
    assert _ids(index.classes) == _ids(n for n in ast.walk(tree) if isinstance(n, ast.ClassDef))
    calls_and_names = index.of_type(ast.Call, ast.Name)
    assert _ids(calls_and_names) == _ids(n for n in ast.walk(tree) if isinstance(n, (ast.Call, ast.Name)))


def test_a_file_is_parsed_once_however_often_it_is_asked_for(monkeypatch):
    # The point of the index: thirty Commandments ask, one parse answers.
    parses = []
    real_parse = ast.parse
    monkeypatch.setattr(code_index_module.ast, "parse", lambda *a, **k: parses.append(1) or real_parse(*a, **k))
    source = SourceFile(path=Path("m.py"), relpath="m.py", text="def f():\n    return 1\n")
    first = code_index(source)
    assert code_index(source) is first
    assert first.functions is first.functions
    assert first.symbols is first.symbols
    assert first.of_type(ast.Return) is first.of_type(ast.Return)
    assert len(parses) == 1


def test_function_info_carries_the_size_and_name_the_detectors_read():
    source = SourceFile(
        path=Path("m.py"),
        relpath="m.py",
        text="class A:\n    def m(self):\n\n        def inner():\n            pass\n        return inner\n",
    )
    found = [(f.qualname, f.name, f.non_blank_loc, f.is_method, f.lineno) for f in code_index(source).functions]
    assert found == [("A.m", "m", 4, True, 2), ("A.m.inner", "inner", 2, True, 4)]


def test_a_file_that_does_not_parse_has_an_empty_index():
    index = CodeIndex(SourceFile(path=Path("m.py"), relpath="m.py", text="def (:\n"))
    assert index.tree is None
    assert index.nodes == () and index.functions == () and index.symbols == () and index.classes == ()


def test_children_of_a_node_no_file_holds_are_its_own():
    # Helpers also walk expressions parsed on the spot (a string annotation).
    expression = ast.parse("a.b(c)", mode="eval").body
    assert _ids(walk(expression)) == _ids(ast.walk(expression))
