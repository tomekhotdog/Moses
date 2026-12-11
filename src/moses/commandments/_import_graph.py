"""Cross-file import graph for in-codebase modules.

Modules are dotted names derived from relpaths (foo/bar.py -> foo.bar,
foo/__init__.py -> foo). Only edges between in-codebase modules are kept.
"""

from __future__ import annotations

import ast

from ._ast_helpers import parse_file


def module_name(relpath: str) -> str:
    parts = relpath[:-3].replace("\\", "/").split("/")  # strip .py
    if parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts)


def module_files(codebase) -> dict[str, str]:
    """Map each in-codebase module name to its relpath."""
    return {module_name(f.relpath): f.relpath for f in codebase.files}


def package_names(codebase) -> set[str]:
    """Module names that are packages (backed by an ``__init__.py``)."""
    return {
        module_name(f.relpath)
        for f in codebase.files
        if f.relpath.replace("\\", "/").rsplit("/", 1)[-1] == "__init__.py"
    }


def _resolve(imp: ast.stmt, current: str, known: set[str], is_package: bool) -> set[str]:
    """Resolve one Import/ImportFrom to the in-codebase modules it targets."""
    targets: set[str] = set()
    if isinstance(imp, ast.Import):
        candidates = [a.name for a in imp.names]
    elif isinstance(imp, ast.ImportFrom):
        if imp.level:
            # Relative: climb `level` packages. Inside a package's __init__,
            # one dot already means the package itself, so climb one less.
            climb = imp.level - 1 if is_package else imp.level
            base = current.split(".") if current else []
            base = base[: len(base) - climb] if len(base) >= climb else []
            prefix = ".".join(base + ([imp.module] if imp.module else []))
        else:
            prefix = imp.module or ""
        # `from p import x` may target module p.x or name x inside module p.
        candidates = [prefix] + [f"{prefix}.{a.name}" if prefix else a.name for a in imp.names]
    else:
        return targets
    for cand in candidates:
        probe = cand
        while probe:  # longest in-codebase prefix wins
            if probe in known:
                targets.add(probe)
                break
            probe = probe.rpartition(".")[0]
    return targets


def build_graph(codebase) -> dict[str, set[str]]:
    modules = {module_name(f.relpath): f for f in codebase.files}
    packages = package_names(codebase)
    graph: dict[str, set[str]] = {m: set() for m in modules}
    known = set(modules)
    for mod, source in modules.items():
        tree = parse_file(source)
        if tree is None:
            continue
        for node in ast.walk(tree):
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                graph[mod] |= _resolve(node, mod, known, mod in packages) - {mod}
    return graph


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


# --- Score v3: rooted module names -----------------------------------------
#
# ``module_name`` above names a module by its path from the Codebase root, so
# an absolute import inside a ``src/`` layout (``src/pkg/a.py`` importing
# ``pkg.b``), or inside a package judged on its own (``moses src/requests``),
# reaches nothing. The functions below name a module as Python imports it.
# ``detect`` uses them; ``evaluate`` keeps the functions above.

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


def rooted_module_name(relpath: str, roots: set[str], top: str = "") -> str:
    """The dotted name ``relpath`` is imported by: its path from its root (the
    longest of ``roots`` above it). ``top`` is the name of the Codebase's top
    directory, which leads the name of a module whose root is ``".."``."""
    path = relpath.replace("\\", "/")[:-3]  # strip .py
    inside = [r for r in roots if r != OUTSIDE and (not r or path.startswith(f"{r}/"))]
    if inside:
        root = max(inside, key=len)
        path = path[len(root) + 1 :] if root else path
    elif top:
        path = f"{top}/{path}"
    parts = path.split("/")
    if parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts)


def rooted_modules(codebase) -> dict:
    """Map each rooted module name to its SourceFile. When two files claim one
    name (under two roots, or ``a.py`` beside ``a/__init__.py``), the first
    keeps it and the other goes by ``./`` and its path, ``.py`` and all: a
    name no import can spell and no other file can claim, since a rooted
    name holds no ``/`` and paths are unique. It stays in the graph, and
    nothing is said to import it."""
    roots = source_roots(codebase)
    top = ""
    if OUTSIDE in roots:
        root = codebase.root.resolve()
        top = (root.parent if root.suffix == ".py" else root).name  # a file judged alone
    modules: dict = {}
    for source in codebase.files:
        name = rooted_module_name(source.relpath, roots, top)
        if name in modules:
            name = "./" + source.relpath.replace("\\", "/")
        modules[name] = source
    return modules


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


def _longest_known(name: str, known: set[str]) -> str | None:
    while name and name not in known:
        name = name.rpartition(".")[0]
    return name or None


def _rooted_targets(imp: ast.stmt, current: str, known: set[str], is_package: bool) -> set[str]:
    """The modules of the Codebase one import statement reaches. ``from p
    import x`` reaches the module ``p.x`` when there is one and ``p`` when
    ``x`` is a name inside it: unlike ``_resolve`` it does not also charge
    ``p`` for handing out its submodule, which would close a cycle between
    every package and the modules it gathers."""
    if isinstance(imp, ast.Import):
        candidates = [alias.name for alias in imp.names]
    else:
        prefix = absolute_module(imp, current, is_package)
        if prefix is None:
            return set()
        candidates = [
            f"{prefix}.{alias.name}" if prefix and f"{prefix}.{alias.name}" in known else prefix
            for alias in imp.names
        ]
    return {target for name in candidates if (target := _longest_known(name, known))}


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
                for child in ast.iter_child_nodes(node)
                if isinstance(child, (ast.stmt, ast.ExceptHandler, ast.match_case))
            )
    return sorted(found, key=lambda node: (node.lineno, node.col_offset))


def rooted_imports(codebase) -> dict[str, list[tuple[ast.stmt, set[str]]]]:
    """For each rooted module, its import statements that reach another module
    of the Codebase, each with the modules it reaches. Imports made only for
    the type checker are left out, and so is a module's import of itself."""
    modules = rooted_modules(codebase)
    known = set(modules)
    imports: dict[str, list[tuple[ast.stmt, set[str]]]] = {}
    for name, source in modules.items():
        tree = parse_file(source)
        listed = []
        for node in _runtime_imports(tree) if tree is not None else ():
            targets = _rooted_targets(node, name, known, is_package_file(source)) - {name}
            if targets:
                listed.append((node, targets))
        imports[name] = listed
    return imports


def build_rooted_graph(codebase) -> dict[str, set[str]]:
    """As ``build_graph``, over rooted module names and without the imports
    made only for the type checker."""
    return {
        name: set().union(*(targets for _node, targets in listed))
        for name, listed in rooted_imports(codebase).items()
    }
