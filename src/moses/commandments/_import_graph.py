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
