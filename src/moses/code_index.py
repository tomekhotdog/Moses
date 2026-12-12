"""CodeIndex: one parse and one structural index of a SourceFile, shared by
every Commandment.

Thirty-odd Commandments each walked every tree of the Codebase, several of
them more than once; on django the walks were most of the run. A file is now
parsed once, and each node's children are listed once, kept on the node, so
that every later walk is a walk over lists. ``walk`` and ``children`` give
exactly the nodes, in exactly the order, of ``ast.walk`` and
``ast.iter_child_nodes``: a detector moved onto them cannot change what it
finds. Trees are never changed after parsing; a node's children are read
once, when its file is indexed, and trusted after.
"""

from __future__ import annotations

import ast
from dataclasses import dataclass
from functools import cached_property
from typing import Iterator

from .models import SourceFile

FunctionNode = ast.FunctionDef | ast.AsyncFunctionDef

_SCOPES = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)


def _listed(node: ast.AST) -> tuple[ast.AST, ...]:
    """The direct children of ``node``, kept on it: ``ast.iter_child_nodes``
    without its two generators per node."""
    found: list[ast.AST] = []
    for name in node._fields:
        value = getattr(node, name, None)
        if isinstance(value, ast.AST):
            found.append(value)
        elif isinstance(value, list):
            found.extend([item for item in value if isinstance(item, ast.AST)])
    listed = node._moses_children = tuple(found)  # type: ignore[attr-defined]
    return listed


def _index(tree: ast.AST) -> list[ast.AST]:
    """List the children of every node of ``tree``; return its nodes in the
    order of ``ast.walk``."""
    found = [tree]
    for node in found:  # the list grows as it is read
        found.extend(_listed(node))
    return found


def children(node: ast.AST) -> tuple[ast.AST, ...]:
    """The direct children of ``node``, as ``ast.iter_child_nodes`` lists them.
    Read from the index of its file; listed on the spot, and kept, for a node
    no file holds (an annotation parsed from a string)."""
    try:
        return node._moses_children  # type: ignore[attr-defined]
    except AttributeError:
        return _listed(node)


def walk(node: ast.AST) -> Iterator[ast.AST]:
    """``node`` and every node under it, in the order of ``ast.walk``
    (breadth first), and as lazily: a caller that stops at the first match
    pays for the nodes before it only."""
    found = [node]
    for current in found:  # the list grows as it is read
        try:
            found.extend(current._moses_children)  # type: ignore[attr-defined]
        except AttributeError:
            found.extend(_listed(current))
        yield current


def walk_with_symbol(tree: ast.AST) -> Iterator[tuple[str, ast.AST]]:
    """Every node under ``tree`` with the qualified name of the innermost
    function, method or class around it ("" at module level). A definition
    is yielded under its own name. Not in source order."""
    pending: list[tuple[str, ast.AST]] = [("", tree)]
    while pending:
        symbol, node = pending.pop()
        for child in children(node):
            inner = symbol
            if isinstance(child, _SCOPES):
                inner = f"{symbol}.{child.name}" if symbol else child.name
            yield inner, child
            pending.append((inner, child))


def sloc(node: ast.AST, source: SourceFile) -> int:
    """Non-blank lines spanned by ``node``."""
    end = getattr(node, "end_lineno", None) or node.lineno
    return sum(1 for line in range(node.lineno, end + 1) if line in source.non_blank_lines)


@dataclass
class FunctionInfo:
    """A function/method discovered in the Codebase."""

    file: SourceFile
    node: FunctionNode
    name: str
    non_blank_loc: int
    qualname: str = ""

    @property
    def lineno(self) -> int:
        return self.node.lineno

    @property
    def is_method(self) -> bool:
        return "." in self.qualname


class CodeIndex:
    """The syntax tree of one SourceFile and what the Commandments ask of it:
    its nodes (by type), its functions and classes with their qualified
    names, and every node with the function or class around it. The tree
    is parsed and its nodes listed when the index is built; every other
    answer is computed on first use and kept. All are empty when the file
    does not parse."""

    def __init__(self, source: SourceFile) -> None:
        self.source = source
        try:
            self.tree: ast.Module | None = ast.parse(source.text, filename=str(source.path))
        except (SyntaxError, ValueError, RecursionError):
            self.tree = None  # RecursionError: nested too deeply for the parser
        # Every node of the tree, in the order of ``ast.walk``.
        self.nodes: tuple[ast.AST, ...] = tuple(_index(self.tree)) if self.tree is not None else ()
        self._by_type: dict[tuple[type, ...], tuple[ast.AST, ...]] = {}

    def of_type(self, *types: type) -> tuple[ast.AST, ...]:
        """The nodes that are instances of any of ``types``, in the order of
        ``ast.walk``."""
        found = self._by_type.get(types)
        if found is None:
            found = self._by_type[types] = tuple(node for node in self.nodes if isinstance(node, types))
        return found

    @property
    def classes(self) -> tuple[ast.ClassDef, ...]:
        """Every class, nested ones too, in the order of ``ast.walk``."""
        return self.of_type(ast.ClassDef)  # type: ignore[return-value]

    @cached_property
    def functions(self) -> tuple[FunctionInfo, ...]:
        """Every function and method, closures too, in source order (depth
        first), each with its qualified name: ``Class.method.inner``."""
        if self.tree is None:
            return ()
        found = []
        # An explicit stack: a recursive walk dies on an expression a few
        # thousand operands deep.
        pending: list[tuple[ast.AST, str]] = [(self.tree, "")]
        while pending:
            node, prefix = pending.pop()
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                qualname = f"{prefix}{node.name}"
                found.append(
                    FunctionInfo(
                        file=self.source,
                        node=node,
                        name=node.name,
                        non_blank_loc=sloc(node, self.source),
                        qualname=qualname,
                    )
                )
                prefix = f"{qualname}."
            elif isinstance(node, ast.ClassDef):
                prefix = f"{prefix}{node.name}."
            pending.extend((child, prefix) for child in reversed(children(node)))
        return tuple(found)

    @cached_property
    def symbols(self) -> tuple[tuple[str, ast.AST], ...]:
        """``walk_with_symbol`` of the tree, kept."""
        return tuple(walk_with_symbol(self.tree)) if self.tree is not None else ()


def code_index(source: SourceFile) -> CodeIndex:
    """The CodeIndex of ``source``, built on first use and kept on the
    SourceFile: one per file and run, with no process-wide cache that could
    outlive the run or confuse two files."""
    index = getattr(source, "_moses_code_index", None)
    if index is None:
        index = source._moses_code_index = CodeIndex(source)  # type: ignore[attr-defined]
    return index
