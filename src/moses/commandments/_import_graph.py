"""Cross-file import graph for in-codebase modules.

A module is named as Python imports it: from the source root it lies under
(``src/`` layouts, a package judged on its own). An import may also spell it
through the namespace packages (directories without ``__init__.py``) above
that root (``ModuleNames``). Only edges between in-codebase modules are kept.
"""

from __future__ import annotations

import ast

from ._ast_helpers import children, parse_file


def cycles(graph: dict[str, set[str]]) -> list[set[str]]:
    """Tarjan SCCs with more than one member (iterative)."""
    index: dict[str, int] = {}
    low: dict[str, int] = {}
    on_stack: set[str] = set()
    stack: list[str] = []
    sccs: list[set[str]] = []
    counter = 0

    def strongconnect(root: str) -> None:
        nonlocal counter
        work = [(root, iter(sorted(graph[root])))]
        index[root] = low[root] = counter
        counter += 1
        stack.append(root)
        on_stack.add(root)
        while work:
            node, it = work[-1]
            advanced = False
            for succ in it:
                if succ not in index:
                    index[succ] = low[succ] = counter
                    counter += 1
                    stack.append(succ)
                    on_stack.add(succ)
                    work.append((succ, iter(sorted(graph[succ]))))
                    advanced = True
                    break
                if succ in on_stack:
                    low[node] = min(low[node], index[succ])
            if advanced:
                continue
            work.pop()
            if work:
                parent = work[-1][0]
                low[parent] = min(low[parent], low[node])
            if low[node] == index[node]:
                scc: set[str] = set()
                while True:
                    w = stack.pop()
                    on_stack.discard(w)
                    scc.add(w)
                    if w == node:
                        break
                if len(scc) > 1:
                    sccs.append(scc)

    for m in sorted(graph):
        if m not in index:
            strongconnect(m)
    return sccs


# A module named by its path from the Codebase root would make an absolute
# import inside a ``src/`` layout (``src/pkg/a.py`` importing ``pkg.b``), or
# inside a package judged on its own (``moses src/requests``), reach nothing:
# the functions below name a module as Python imports it.

OUTSIDE = ".."  # the root of a Codebase whose top directory is itself a package


def _directory(relpath: str) -> str:
    return relpath.replace("\\", "/").rpartition("/")[0]


def _root_of(directory: str, packages: set[str]) -> str:
    """The directory above the outermost package that holds ``directory``, or
    ``directory`` itself when no package does."""
    if "" in packages:
        return OUTSIDE
    parts = directory.split("/") if directory else []
    for stop in range(1, len(parts) + 1):
        if "/".join(parts[:stop]) in packages:
            return "/".join(parts[: stop - 1])
    return directory


def source_roots(codebase) -> set[str]:
    """The directories that hold top-level packages or modules, relative to
    the Codebase root. A file's root is the directory above the outermost
    package (a directory with an ``__init__.py`` among the Codebase's files)
    on the way down to it, and its own directory when there is none. A
    directory without ``__init__.py`` inside a package is therefore part of
    that package (``flask/sansio``), not a root. ``""`` is the top directory;
    ``".."`` stands for the directory above it, when the top directory is
    itself a package."""
    packages = {_directory(f.relpath) for f in codebase.files if is_package_file(f)}
    return {_root_of(_directory(f.relpath), packages) for f in codebase.files}


def _rooted(relpath: str, roots: set[str], top: str) -> tuple[str | None, list[str]]:
    """The root ``relpath`` is named from (``None`` for ``".."``) and its
    path below that root, by parts, ``.py`` stripped."""
    path = relpath.replace("\\", "/")[:-3]  # strip .py
    inside = [r for r in roots if r != OUTSIDE and (not r or path.startswith(f"{r}/"))]
    root = max(inside, key=len) if inside else None
    if root:
        path = path[len(root) + 1 :]
    elif root is None and top:
        path = f"{top}/{path}"
    return root, path.split("/")


def _dotted(parts: list[str]) -> str:
    return ".".join(parts[:-1] if parts[-1] == "__init__" else parts)


def rooted_module_name(relpath: str, roots: set[str], top: str = "") -> str:
    """The dotted name ``relpath`` is imported by: its path from its root (the
    longest of ``roots`` above it). ``top`` is the name of the Codebase's top
    directory, which leads the name of a module whose root is ``".."``."""
    return _dotted(_rooted(relpath, roots, top)[1])


def _spellings(relpath: str, roots: set[str], top: str) -> list[str]:
    """Every dotted name ``relpath`` can be imported by, its rooted name
    first, then one per directory above its root, nearest first. The
    directories between the top of the Codebase and a root hold no
    ``__init__.py``: each is a namespace package (PEP 420) to Python when the
    directory above it is on the path, so ``app/core.py`` is ``core`` to a
    script in ``app/`` and ``app.core`` to a test, and ``src/app/core.py``
    is also ``app.core``. The last name is the module's path from the top."""
    root, below = _rooted(relpath, roots, top)
    above = root.split("/") if root else []
    return [_dotted(above[start:] + below) for start in range(len(above), -1, -1)]


class ModuleNames:
    """How the modules of a Codebase are named and how imports spell them.

    ``modules`` maps each rooted name to its file: the identity rules key
    modules by. ``spelled`` maps every dotted name an import may use for a
    module of the Codebase to its rooted name: the rooted names themselves,
    then the names through the namespace packages above each root. Where
    two modules share a spelling the rooted name wins, then the file listed
    first. Relative imports climb a module's path from the top of the
    Codebase, so ``from ..core import x`` in ``app/api/routes.py`` reaches
    ``app/core.py`` though ``app`` has no ``__init__.py``."""

    def __init__(self, codebase) -> None:
        roots = source_roots(codebase)
        top = ""
        if OUTSIDE in roots:
            root = codebase.root.resolve()
            top = (root.parent if root.suffix == ".py" else root).name  # a file judged alone
        self.modules: dict = {}
        self._full: dict[str, str] = {}
        others: list[tuple[str, list[str]]] = []
        for source in codebase.files:
            spellings = _spellings(source.relpath, roots, top)
            name = spellings[0]
            if name in self.modules:
                name = "./" + source.relpath.replace("\\", "/")
            self.modules[name] = source
            self._full[name] = spellings[-1]
            others.append((name, spellings[1:]))
        self.spelled: dict[str, str] = {name: name for name in self.modules}
        for name, spellings in others:
            for spelling in spellings:
                self.spelled.setdefault(spelling, name)
        # files discovery found and left out (generated, vendored, excluded):
        # an import of one reaches that module, which is not judged, rather
        # than the package above it
        self.unjudged: dict[str, str] = {}
        for relpath in getattr(codebase, "unjudged", ()) or ():
            spellings = _spellings(relpath, roots, top)
            for spelling in spellings:
                self.unjudged.setdefault(spelling, spellings[0])

    def origin(self, imp: ast.ImportFrom, module: str) -> str | None:
        """The dotted name of the module ``imp`` in ``module`` imports from,
        as spelled (``None`` above the top package): see ``absolute_module``."""
        return absolute_module(imp, self._full[module], is_package_file(self.modules[module]))


def rooted_modules(codebase) -> dict:
    """Map each rooted module name to its SourceFile. When two files claim one
    name (under two roots, or ``a.py`` beside ``a/__init__.py``), the first
    keeps it and the other goes by ``./`` and its path, ``.py`` and all: a
    name no other file can claim, since a rooted name holds no ``/`` and
    paths are unique. Imports reach it only by a longer spelling
    (``ModuleNames``), such as its path from the top."""
    return dict(ModuleNames(codebase).modules)


def is_package_file(source) -> bool:
    return source.relpath.replace("\\", "/").rpartition("/")[2] == "__init__.py"


def absolute_module(imp: ast.ImportFrom, current: str, is_package: bool) -> str | None:
    """The dotted name of the module ``imp`` imports from, as seen from the
    rooted module ``current``. A relative import climbs one package per dot;
    inside a package's ``__init__`` the first dot is the package itself.

    ``None`` for a relative import that climbs above the top package, which
    Python refuses: it reaches no module, not a top-level one. A top-level
    module that imports relatively shows that its directory is a namespace
    package (one without ``__init__.py``, which is then its root): its dot
    is that directory, and its siblings are top-level names."""
    if not imp.level:
        return imp.module or ""
    climb = imp.level - 1 if is_package else imp.level
    base = current.split(".") if current else []
    in_package = len(base) > 1 or is_package
    if climb > len(base) or (climb == len(base) and in_package):
        return None
    return ".".join(base[: len(base) - climb] + ([imp.module] if imp.module else []))


def _longest_known(name: str, known) -> str | None:
    while name and name not in known:
        name = name.rpartition(".")[0]
    return name or None


def _rooted_targets(imp: ast.stmt, current: str, names: ModuleNames, known: dict[str, str]) -> set[str]:
    """The modules of the Codebase one import statement reaches, by rooted
    name; ``known`` maps the spellings to look for. ``from p import x``
    reaches the module ``p.x`` when there is one and ``p`` when ``x`` is a
    name inside it: it does not also charge ``p`` for handing out its
    submodule, which would close a cycle between every package and the
    modules it gathers."""
    if isinstance(imp, ast.Import):
        candidates = [alias.name for alias in imp.names]
    else:
        prefix = names.origin(imp, current)
        if prefix is None:
            return set()
        candidates = [
            f"{prefix}.{alias.name}" if prefix and f"{prefix}.{alias.name}" in known else prefix
            for alias in imp.names
        ]
    return {known[target] for name in candidates if (target := _longest_known(name, known))}


def _is_type_checking(test: ast.expr) -> bool:
    name = test.id if isinstance(test, ast.Name) else getattr(test, "attr", None)
    return name == "TYPE_CHECKING"


def _runtime_imports(tree: ast.Module) -> list[ast.stmt]:
    """Every ``import`` of ``tree`` that can run, in source order: those under
    ``if TYPE_CHECKING:`` exist for the type checker alone."""
    found = []
    pending: list[ast.AST] = [tree]
    while pending:
        node = pending.pop()
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            found.append(node)
        elif isinstance(node, ast.If) and _is_type_checking(node.test):
            pending.extend(node.orelse)
        elif isinstance(node, ast.stmt) or isinstance(node, (ast.Module, ast.ExceptHandler, ast.match_case)):
            pending.extend(
                child
                for child in children(node)
                if isinstance(child, (ast.stmt, ast.ExceptHandler, ast.match_case))
            )
    return sorted(found, key=lambda node: (node.lineno, node.col_offset))


def rooted_imports(codebase) -> dict[str, list[tuple[ast.stmt, set[str]]]]:
    """For each rooted module, its import statements that reach another module
    of the Codebase, each with the modules it reaches. Imports made only for
    the type checker are left out, and so is a module's import of itself."""
    names = ModuleNames(codebase)
    modules = names.modules
    known = {**names.unjudged, **names.spelled}
    imports: dict[str, list[tuple[ast.stmt, set[str]]]] = {}
    for name, source in modules.items():
        tree = parse_file(source)
        listed = []
        for node in _runtime_imports(tree) if tree is not None else ():
            targets = (_rooted_targets(node, name, names, known) & modules.keys()) - {name}
            if targets:
                listed.append((node, targets))
        imports[name] = listed
    return imports


def build_rooted_graph(codebase) -> dict[str, set[str]]:
    """Module -> the in-codebase modules it imports, over rooted module names
    and without the imports made only for the type checker."""
    return {
        name: set().union(*(targets for _node, targets in listed))
        for name, listed in rooted_imports(codebase).items()
    }
