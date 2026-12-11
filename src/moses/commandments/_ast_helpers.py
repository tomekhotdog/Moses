"""Shared AST primitives. Commandment files import only from helper modules
(`_ast_helpers`, `_complexity`, `_import_graph`) + models.

The only shared toolkit: parse_file, iter_functions, FunctionInfo, the
class-shape predicates (base_names, decorator_names, is_abstraction,
is_data_type), plus the small numeric helpers clamp/mean/percentile.
"""

from __future__ import annotations

import ast
import re
import tokenize
from bisect import bisect_right
from dataclasses import dataclass
from typing import Callable, Iterable, Iterator

from ..models import Codebase, SourceFile

FunctionNode = ast.FunctionDef | ast.AsyncFunctionDef

_NEWLINES = re.compile(r"\r\n|\r|\n")  # as the parser breaks lines

_UNSET = object()


def parse_file(source: SourceFile) -> ast.Module | None:
    """Parse a SourceFile into a module AST, or None on SyntaxError.

    Memoised on the SourceFile instance to avoid re-parsing within a run,
    without a process-global cache that could leak across runs or reuse ids.
    """
    cached = getattr(source, "_moses_ast", _UNSET)
    if cached is not _UNSET:
        return cached
    try:
        tree = ast.parse(source.text, filename=str(source.path))
    except (SyntaxError, ValueError, RecursionError):
        tree = None  # RecursionError: nested too deeply for the parser
    source._moses_ast = tree  # type: ignore[attr-defined]
    return tree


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


def is_string_statement(statement: ast.stmt) -> bool:
    """A string standing alone as a statement: a docstring, or a note left in
    a body. It does nothing, so it is not counted as a statement anywhere."""
    return (
        isinstance(statement, ast.Expr)
        and isinstance(statement.value, ast.Constant)
        and isinstance(statement.value.value, str)
    )


def _own_lines(statement: ast.stmt) -> tuple[int, int]:
    """The lines of a statement that are not lines of a statement inside it:
    all of a simple statement, the header of a compound one."""
    inner = statement.cases[0].body if isinstance(statement, ast.Match) else getattr(statement, "body", None)
    if not inner:
        return statement.lineno, statement.end_lineno or statement.lineno
    return statement.lineno, max(statement.lineno, inner[0].lineno - 1)


def statement_lines(source: SourceFile) -> list[tuple[int, int]]:
    """(first line, last line) of every statement of ``source``, docstrings
    aside, in source order. A compound statement counts by its header, which
    runs up to its first inner statement (comments in between included); the
    statements in its body are counted themselves. Decorator lines and the
    ``except``, ``else``, ``finally`` and later ``case`` lines belong to no
    statement. Empty when the file does not parse. Memoised on the SourceFile,
    as ``parse_file`` is."""
    cached = getattr(source, "_moses_statement_lines", None)
    if cached is None:
        tree = parse_file(source)
        nodes = ast.walk(tree) if tree is not None else ()
        cached = sorted(
            _own_lines(node) for node in nodes if isinstance(node, ast.stmt) and not is_string_statement(node)
        )
        source._moses_statement_lines = cached  # type: ignore[attr-defined]
    return cached


def statement_columns(source: SourceFile) -> list[int]:
    """The column each statement of ``statement_lines(source)`` begins at,
    in the same order: statements sharing their lines are ordered by
    column. Memoised on the SourceFile."""
    cached = getattr(source, "_moses_statement_columns", None)
    if cached is None:
        tree = parse_file(source)
        nodes = ast.walk(tree) if tree is not None else ()
        cached = [
            column
            for *_lines, column in sorted(
                (*_own_lines(node), node.col_offset)
                for node in nodes
                if isinstance(node, ast.stmt) and not is_string_statement(node)
            )
        ]
        source._moses_statement_columns = cached  # type: ignore[attr-defined]
    return cached


def sloc(node: ast.AST, source: SourceFile) -> int:
    """Non-blank lines spanned by ``node``."""
    end = getattr(node, "end_lineno", None) or node.lineno
    return sum(1 for line in range(node.lineno, end + 1) if line in source.non_blank_lines)


def iter_functions(codebase: Codebase) -> Iterator[FunctionInfo]:
    """Yield every function and method in the Codebase."""
    for source in codebase.files:
        tree = parse_file(source)
        if tree is None:
            continue
        yield from _iter_functions_in_tree(tree, source)


def _iter_functions_in_tree(tree: ast.Module, source: SourceFile) -> Iterator[FunctionInfo]:
    # An explicit stack, in source order: a recursive walk dies on an
    # expression a few thousand operands deep, and one such file would take
    # every rule that lists functions down with it.
    pending: list[tuple[ast.AST, str]] = [(tree, "")]
    while pending:
        node, prefix = pending.pop()
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            qual = f"{prefix}{node.name}"
            yield FunctionInfo(
                file=source,
                node=node,
                name=node.name,
                non_blank_loc=sloc(node, source),
                qualname=qual,
            )
            prefix = f"{qual}."
        elif isinstance(node, ast.ClassDef):
            prefix = f"{prefix}{node.name}."
        pending.extend((child, prefix) for child in reversed(list(ast.iter_child_nodes(node))))


def iter_classes(codebase: Codebase) -> Iterator[tuple[SourceFile, ast.ClassDef]]:
    """Yield (file, ClassDef) for every class in the Codebase."""
    for source in codebase.files:
        tree = parse_file(source)
        if tree is None:
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.ClassDef):
                yield source, node


def methods_of(cls: ast.ClassDef) -> list[FunctionNode]:
    return [n for n in cls.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]


def base_names(cls: ast.ClassDef) -> list[str]:
    names = []
    for base in cls.bases:
        if isinstance(base, ast.Name):
            names.append(base.id)
        elif isinstance(base, ast.Attribute):
            names.append(base.attr)
    return names


def decorator_names(node) -> list[str]:
    names = []
    for dec in node.decorator_list:
        target = dec.func if isinstance(dec, ast.Call) else dec
        if isinstance(target, ast.Name):
            names.append(target.id)
        elif isinstance(target, ast.Attribute):
            names.append(target.attr)
    return names


def _metaclass_is_abcmeta(cls: ast.ClassDef) -> bool:
    for kw in cls.keywords:
        if kw.arg == "metaclass":
            v = kw.value
            name = v.id if isinstance(v, ast.Name) else getattr(v, "attr", "")
            if name == "ABCMeta":
                return True
    return False


def is_abstraction(cls: ast.ClassDef) -> bool:
    if "ABC" in set(base_names(cls)) or _metaclass_is_abcmeta(cls):
        return True
    return any("abstractmethod" in decorator_names(m) for m in methods_of(cls))


_DATA_BASES = frozenset(
    {"Enum", "IntEnum", "StrEnum", "Flag", "IntFlag", "NamedTuple", "Protocol",
     "Exception", "BaseException"}
)


def is_data_type(cls: ast.ClassDef) -> bool:
    """TinyType-family classes (dataclass / Enum / NamedTuple / Protocol /
    Exception subclasses): data or structural contracts, not behavioural API."""
    if "dataclass" in decorator_names(cls):
        return True
    bases = set(base_names(cls))
    if bases & _DATA_BASES:
        return True
    return any(b.endswith("Error") or b.endswith("Exception") for b in bases)


def is_dunder(name: str) -> bool:
    return name.startswith("__") and name.endswith("__")


def is_private(name: str) -> bool:
    return name.startswith("_") and not is_dunder(name)


def param_names(node: FunctionNode, *, skip_self: bool = True) -> list[str]:
    """Positional + keyword-only param names, optionally skipping self/cls."""
    args = node.args
    names = [a.arg for a in args.posonlyargs]
    names += [a.arg for a in args.args]
    names += [a.arg for a in args.kwonlyargs]
    if args.vararg:
        names.append(args.vararg.arg)
    if args.kwarg:
        names.append(args.kwarg.arg)
    if skip_self and names and names[0] in ("self", "cls"):
        names = names[1:]
    return names


def required_param_count(node: FunctionNode, *, skip_self: bool = True) -> int:
    """Count params with no default value (excluding *args/**kwargs)."""
    args = node.args
    positional = list(args.posonlyargs) + list(args.args)
    n_defaults = len(args.defaults)
    required_positional = positional[: len(positional) - n_defaults]
    if skip_self and required_positional and required_positional[0].arg in ("self", "cls"):
        required_positional = required_positional[1:]
    required_kwonly = sum(1 for d in args.kw_defaults if d is None)
    return len(required_positional) + required_kwonly


def clamp(value: float, lo: float = 0.0, hi: float = 100.0) -> float:
    return max(lo, min(hi, value))


def mean(values: Iterable[float]) -> float:
    values = list(values)
    if not values:
        return 0.0
    return sum(values) / len(values)


def percentile(values: list[float], q: float) -> float:
    """Linear-interpolation percentile; ``q`` in [0, 100]."""
    if not values:
        return 0.0
    ordered = sorted(values)
    if len(ordered) == 1:
        return float(ordered[0])
    rank = (q / 100.0) * (len(ordered) - 1)
    low = int(rank)
    high = min(low + 1, len(ordered) - 1)
    frac = rank - low
    return ordered[low] * (1 - frac) + ordered[high] * frac


_SCOPES = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)


def walk_with_symbol(tree: ast.Module) -> Iterator[tuple[str, ast.AST]]:
    """Every node under ``tree`` with the qualified name of the innermost
    function, method or class around it ("" at module level). A definition is
    yielded under its own name. Not in source order."""
    pending: list[tuple[str, ast.AST]] = [("", tree)]
    while pending:
        symbol, node = pending.pop()
        for child in ast.iter_child_nodes(node):
            inner = symbol
            if isinstance(child, _SCOPES):
                inner = f"{symbol}.{child.name}" if symbol else child.name
            yield inner, child
            pending.append((inner, child))


def symbol_at(tree: ast.Module) -> Callable[..., str]:
    """A lookup from a line number to the qualified name of the innermost
    function, method or class holding that line ("" at module level).

    Given the column too, a line after the last statement of a body (a closing
    comment) still belongs to that body: it is indented into it and no
    statement comes between.
    """
    scopes = [
        (node.lineno, node.end_lineno or node.lineno, symbol, node.col_offset)
        for symbol, node in walk_with_symbol(tree)
        if isinstance(node, _SCOPES)
    ]
    starts = sorted(node.lineno for node in ast.walk(tree) if isinstance(node, ast.stmt))

    def follows(scope, line: int, column: int) -> bool:
        _first, last, _symbol, indent = scope
        between = bisect_right(starts, line) - bisect_right(starts, last)
        return last < line and indent < column and not between

    def lookup(line: int, column: int | None = None) -> str:
        holding = [scope for scope in scopes if scope[0] <= line <= scope[1]]
        if column is not None:
            holding += [scope for scope in scopes if follows(scope, line, column)]
        return max(holding, default=(0, 0, ""))[2]  # the latest start is the innermost

    return lookup


def own_nodes(block) -> Iterator[ast.AST]:
    """The nodes in the body of ``block`` (a function, a handler, any node with
    a ``body``) that belong to it and not to a function, lambda or class
    defined inside it."""
    pending: list[ast.AST] = list(block.body)
    while pending:
        node = pending.pop()
        yield node
        if not isinstance(node, (*_SCOPES, ast.Lambda)):
            pending.extend(ast.iter_child_nodes(node))


def own_lines(statement: ast.stmt) -> tuple[int, int]:
    """(first line, last line) of ``statement`` itself: all of a simple
    statement, the header of a compound one. The Span of a smell found in
    the statement and not in the statements inside it."""
    return _own_lines(statement)


def def_span(function: FunctionNode) -> tuple[int, int]:
    """(first line, last line) of the ``def`` statement of ``function``: its
    ``def`` line through the end of its signature. The Span of a smell of the
    signature; the body is not part of it."""
    return _own_lines(function)


def class_header_span(cls: ast.ClassDef, source: SourceFile) -> tuple[int, int]:
    """(first line, last line) of the header of ``cls``: from its first
    decorator, or its ``class`` line, to the line of the colon that opens its
    body. The Span of a smell of the class statement, not of its body."""
    first = min((decorator.lineno for decorator in cls.decorator_list), default=cls.lineno)
    lines = _NEWLINES.split(source.text)[cls.lineno - 1 :]
    readline = iter(f"{line}\n" for line in lines).__next__
    depth = 0
    try:
        for token in tokenize.generate_tokens(readline):
            if token.type != tokenize.OP:
                continue
            if token.string in "([{":
                depth += 1
            elif token.string in ")]}":
                depth -= 1
            elif token.string == ":" and depth == 0:
                return first, cls.lineno + token.start[0] - 1
    except (tokenize.TokenError, SyntaxError, StopIteration):
        pass
    return first, _own_lines(cls)[1]


_OWN_ROOTS = frozenset({"object", "Generic"})


def stands_alone(cls: ast.ClassDef) -> bool:
    """No base but ``object`` or ``Generic[...]``: everything the class has is
    in its own text. With any other base, state and methods it inherits are
    invisible in it."""
    for base in cls.bases:
        target = base.value if isinstance(base, ast.Subscript) else base
        name = target.id if isinstance(target, ast.Name) else getattr(target, "attr", None)
        if name not in _OWN_ROOTS:
            return False
    return True


def leaves_methods_to_subclasses(cls: ast.ClassDef) -> bool:
    """Whether a method of ``cls`` only raises ``NotImplementedError``: how a
    base class is made abstract without ``abc``."""
    for method in methods_of(cls):
        body = [statement for statement in method.body if not is_string_statement(statement)]
        if len(body) != 1 or not isinstance(body[0], ast.Raise):
            continue
        raised = body[0].exc
        raised = raised.func if isinstance(raised, ast.Call) else raised
        if isinstance(raised, ast.Name) and raised.id == "NotImplementedError":
            return True
    return False


def is_closure(function: FunctionInfo) -> bool:
    """Whether ``function`` is defined inside another function (directly, or
    in a class defined there): only the function around it calls it, so its
    signature is nobody else's business."""
    nested = getattr(function.file, "_moses_closures", None)
    if nested is None:
        nested = set()
        tree = parse_file(function.file)
        pending: list[tuple[ast.AST, bool]] = [(tree, False)] if tree is not None else []
        while pending:
            node, inside = pending.pop()
            is_function = isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
            if is_function and inside:
                nested.add(id(node))
            pending.extend((child, inside or is_function) for child in ast.iter_child_nodes(node))
        function.file._moses_closures = nested  # type: ignore[attr-defined]
    return id(function.node) in nested


_COMPREHENSIONS = (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)
_NAME_SCOPES = (*_SCOPES, ast.Lambda, *_COMPREHENSIONS)


def _bound_in(scope: ast.AST) -> set[str]:
    """The names a nested function, lambda, class or comprehension binds for
    itself, and so hides from the scope around it."""
    if isinstance(scope, _COMPREHENSIONS):
        return {
            node.id
            for generator in scope.generators
            for node in ast.walk(generator.target)
            if isinstance(node, ast.Name)
        }
    bound: set[str] = set()
    if isinstance(scope, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
        args = scope.args
        every = (*args.posonlyargs, *args.args, *args.kwonlyargs, args.vararg, args.kwarg)
        bound |= {arg.arg for arg in every if arg is not None}
    if not isinstance(scope, ast.Lambda):
        nodes = list(own_nodes(scope))
        shared = {
            name for node in nodes if isinstance(node, (ast.Global, ast.Nonlocal)) for name in node.names
        }
        bound |= {
            node.id
            for node in nodes
            if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store) and node.id not in shared
        }
    return bound


def scope_names(function: FunctionNode) -> list[ast.Name]:
    """Every ``Name`` in the body of ``function`` that refers to a variable of
    its own scope, wherever it is read: a closure or a comprehension reading
    it counts, a nested function, lambda, class or comprehension that binds
    the name itself has its own. Not in source order."""
    found: list[ast.Name] = []
    pending: list[tuple[ast.AST, frozenset[str]]] = [(statement, frozenset()) for statement in function.body]
    while pending:
        node, hidden = pending.pop()
        if isinstance(node, _NAME_SCOPES):
            hidden = hidden | _bound_in(node)
        elif isinstance(node, ast.Name) and node.id not in hidden:
            found.append(node)
        pending.extend((child, hidden) for child in ast.iter_child_nodes(node))
    return found


def binding_statements(source: SourceFile) -> dict[int, ast.stmt]:
    """For each name bound in ``source`` (a ``Name`` in a store context, by
    id), the innermost statement binding it. Memoised on the SourceFile."""
    cached = getattr(source, "_moses_binding_statements", None)
    if cached is None:
        cached = {}
        tree = parse_file(source)
        pending: list[tuple[ast.AST, ast.stmt | None]] = [(tree, None)] if tree is not None else []
        while pending:
            node, statement = pending.pop()
            if isinstance(node, ast.stmt):
                statement = node
            elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store) and statement is not None:
                cached[id(node)] = statement
            pending.extend((child, statement) for child in ast.iter_child_nodes(node))
        source._moses_binding_statements = cached  # type: ignore[attr-defined]
    return cached
