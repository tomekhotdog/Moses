"""Commandment 33's reasons for an Application: public names and modules no
source uses.

With ``application = true`` (``[tool.moses.rules.C33]``), the Codebase is an
Application: nothing outside it calls its public names, so a public name no
source uses is dead too. Off by default, because a library's public names
are its API and their callers are elsewhere. Judged over non-test files, and
only non-test files count as uses: a feature scaffolded with tests and never
wired in is what this looks for. Words in the files at the root that start
the code count as uses too (``PROJECT_FILES``: ``pyproject.toml``,
``setup.cfg``, a ``Dockerfile``, a ``Procfile``, compose files, a
``Makefile``…), so an entry point (``"pkg.cli:main"``) or a server command
line (``uvicorn app.main:app``) names its module and function.

- ``unused_public``: a module-level public function or class, or a public
  method of a class whose only base is ``object``, that no source refers to
  outside its own definition (the references ``unused_private`` counts). The
  Span is the definition, the symbol its name (``Class.method``), the
  detail ``tests`` how often test files refer to it. Left alone: decorated
  definitions (a class's ``@dataclass`` aside), dunders, methods of a
  subclass (its base or a framework may call them), and the methods of a
  class that is itself reported.
- ``orphan_module``: a non-test module of a regular package (a directory
  with ``__init__.py``) that no other non-test module imports at run time
  and whose dotted name no string of another non-test file, nor the project
  files, holds (``importlib.import_module("pkg.plugins.slack")``, a dotted
  path in settings). The Span is the module, line 1 to its last statement;
  its definitions are not reported on their own. Left alone: ``__init__``,
  ``__main__`` and ``conftest`` modules, a module with an
  ``if __name__ == "__main__":`` block, modules outside any package, and
  modules a framework imports by file name (``_LOADED_BY_NAME``: Django's
  ``admin.py``, ``models.py``…, Celery's ``tasks.py``; any ``migrations``
  package).

A module in ``a/b/`` where ``b/`` has an ``__init__.py`` and ``a/`` has none
is in a regular package (``b``, or ``a.b`` through a namespace package): it
can be an orphan.
"""

from __future__ import annotations

import ast
import re
from collections import Counter
from pathlib import Path

from ..models import Violation
from ._ast_helpers import decorator_names, parse_file, statement_lines, walk
from ._import_graph import ModuleNames, is_package_file, rooted_imports

NUMBER = 33  # these are Commandment 33's Violations
DEFINITIONS = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
MAX_NAMING_STRING = 200  # longer strings are text, not names
# Files at the root that name code to start it: entry points
# ("pkg.cli:main"), server command lines ("uvicorn app.main:app"). Globs.
PROJECT_FILES = (
    "pyproject.toml", "setup.cfg", "setup.py", "tox.ini", "Makefile", "Procfile",
    "Dockerfile", "Dockerfile.*", "docker-compose*.yml", "docker-compose*.yaml",
    "compose*.yml", "compose*.yaml",
)
MAX_PROJECT_FILE = 200_000  # characters of a project file read for names
_NEVER_ORPHANS = frozenset({"__init__.py", "__main__.py", "conftest.py"})
# Frameworks import these by file name, never by an import statement: Django
# the admin, apps, models, urls, views, signals and tests modules of every
# installed app (and its migrations), Celery every app's tasks module.
_LOADED_BY_NAME = frozenset({
    "admin.py", "apps.py", "models.py", "urls.py", "views.py", "signals.py", "tests.py",
    "tasks.py",
})
_INERT_CLASS_DECORATORS = frozenset({"dataclass"})  # adds methods, registers nothing


WORD = re.compile(r"\w+")


def references(tree: ast.Module) -> Counter:
    """How often each name is referred to: read, reached as an attribute, or
    imported from this module's siblings."""
    counts: Counter = Counter()
    for node in walk(tree):
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
            counts[node.id] += 1
        elif isinstance(node, ast.Attribute):
            counts[node.attr] += 1
        elif isinstance(node, ast.ImportFrom):
            counts.update(alias.name for alias in node.names)
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            if len(node.value) <= MAX_NAMING_STRING:
                # __all__, getattr(module, "name"), a "list[_Row]" annotation
                counts.update(set(WORD.findall(node.value)))
    return counts


_DOTTED = re.compile(r"\w+(?:\.\w+)*")


def _dotted_names(text: str) -> set[str]:
    """Every dotted name in ``text`` and each of its leading parts:
    ``"pkg.cli:main"`` names ``pkg``, ``pkg.cli`` and ``main``."""
    found = set()
    for word in _DOTTED.findall(text):
        parts = word.split(".")
        found.update(".".join(parts[:stop]) for stop in range(1, len(parts) + 1))
    return found


def _short_strings(tree: ast.Module) -> list[str]:
    return [
        node.value
        for node in walk(tree)
        if isinstance(node, ast.Constant) and isinstance(node.value, str)
        and len(node.value) <= MAX_NAMING_STRING
    ]


def _project_text(codebase) -> str:
    """The project files at the root, read as text: an entry point there
    (``serve = "pkg.cli:main"``, ``CMD uvicorn app.main:app``) is a use of a
    function and of its module. A ``setup.py`` judged as source is read as
    source. A link, or a file that resolves outside the root, is not read:
    the tree may be untrusted, and what lies outside it is not its own."""
    root = Path(codebase.root).resolve()
    judged = {source.relpath for source in codebase.files}
    paths = sorted({path for pattern in PROJECT_FILES for path in root.glob(pattern)})
    texts = []
    for path in paths:
        if path.name in judged or path.is_symlink() or not path.is_file():
            continue
        if not path.resolve().is_relative_to(root):
            continue
        try:
            with open(path, encoding="utf-8", errors="replace") as handle:
                texts.append(handle.read(MAX_PROJECT_FILE))
        except OSError:
            continue  # unreadable: it names nothing
    return "\n".join(texts)


def _runs_as_script(tree: ast.Module) -> bool:
    """An ``if __name__ == "__main__":`` block: the module is run, not imported."""
    for node in tree.body:
        if isinstance(node, ast.If) and isinstance(node.test, ast.Compare):
            sides = [node.test.left, *node.test.comparators]
            if any(isinstance(side, ast.Name) and side.id == "__name__" for side in sides) and any(
                isinstance(side, ast.Constant) and side.value == "__main__" for side in sides
            ):
                return True
    return False


def _imported(codebase, names: ModuleNames) -> set[str]:
    """The modules some non-test module imports at run time, by rooted name."""
    return {
        target
        for importer, listed in rooted_imports(codebase).items()
        if not names.modules[importer].is_test
        for _node, targets in listed
        for target in targets
    }


def _named_by(codebase, names: ModuleNames, project_text: str) -> dict[str, set[str]]:
    """Each module some text names by a dotted name, with the relpaths of the
    non-test files whose strings name it (``""`` for the project files)."""
    texts = [("", project_text)] + [
        (source.relpath, text)
        for source in codebase.files
        if not source.is_test and (tree := parse_file(source)) is not None
        for text in _short_strings(tree)
    ]
    named: dict[str, set[str]] = {}
    for relpath, text in texts:
        for word in _dotted_names(text):
            if word in names.spelled:
                named.setdefault(names.spelled[word], set()).add(relpath)
    return named


def _orphan_modules(codebase, project_text: str) -> list:
    """The non-test modules of regular packages that no other non-test module
    imports and no string names: (SourceFile, last line)."""
    names = ModuleNames(codebase)
    used = _imported(codebase, names)
    named_by = _named_by(codebase, names, project_text)
    packages = {
        source.relpath.replace("\\", "/").rpartition("/")[0]
        for source in codebase.files
        if is_package_file(source)
    }
    found = []
    for name, source in names.modules.items():
        directory, _slash, filename = source.relpath.replace("\\", "/").rpartition("/")
        if source.is_test or filename in _NEVER_ORPHANS or directory not in packages:
            continue
        if filename in _LOADED_BY_NAME or "migrations" in directory.split("/"):
            continue  # a framework imports it by convention
        if name in used or named_by.get(name, set()) - {source.relpath}:
            continue
        statements = statement_lines(source)
        if statements and not _runs_as_script(parse_file(source)):
            found.append((source, max(end for _start, end in statements)))
    return found


def _registers(node) -> bool:
    """A decorator that may hand the definition to a framework, which calls
    it by contract rather than by name."""
    if isinstance(node, ast.ClassDef):
        return bool(set(decorator_names(node)) - _INERT_CLASS_DECORATORS)
    return bool(node.decorator_list)


def _is_public(node) -> bool:
    return not node.name.startswith("_") and not _registers(node)


def _own_methods(cls: ast.ClassDef) -> list:
    """The public methods of a class whose only base is ``object``: a method
    of a subclass may be called through its base, or by a framework."""
    if cls.keywords or any(not (isinstance(b, ast.Name) and b.id == "object") for b in cls.bases):
        return []
    return [
        node for node in cls.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and _is_public(node)
    ]


def _unused_public(tree: ast.Module, uses: Counter) -> list[tuple[str, ast.AST]]:
    """(symbol, definition) of each public function, class or method that no
    reference in ``uses`` reaches outside the definition itself. A dead
    class is reported, not each of its methods."""
    found = []
    for node in tree.body:
        if not isinstance(node, DEFINITIONS) or not _is_public(node):
            continue
        if uses[node.name] == references(node)[node.name]:
            found.append((node.name, node))
        elif isinstance(node, ast.ClassDef):
            found.extend(
                (f"{node.name}.{method.name}", method)
                for method in _own_methods(node)
                if uses[method.name] == references(method)[method.name]
            )
    return found


def _uses(codebase, trees, project_text: str) -> tuple[Counter, Counter]:
    """References from the non-test files and the project files, and
    references from the test files, the view's and those it set aside."""
    uses: Counter = Counter(WORD.findall(project_text))
    from_tests: Counter = Counter()
    for source, tree in trees:
        (from_tests if source.is_test else uses).update(references(tree))
    for source in codebase.set_aside_tests:
        if (tree := parse_file(source)) is not None:
            from_tests.update(references(tree))
    return uses, from_tests


def application_violations(codebase, trees) -> list[Violation]:
    """``unused_public`` and ``orphan_module`` over the non-test files, with
    uses counted from non-test files and the project files alone."""
    project_text = _project_text(codebase)
    orphans = {source.relpath: last for source, last in _orphan_modules(codebase, project_text)}
    found = [
        Violation(NUMBER, "orphan_module", relpath, 1, last) for relpath, last in orphans.items()
    ]
    uses, from_tests = _uses(codebase, trees, project_text)
    for source, tree in trees:
        if source.is_test or source.relpath in orphans:
            continue  # an orphan's definitions are part of it
        found.extend(
            Violation(
                commandment=NUMBER, reason="unused_public", file=source.relpath,
                line=node.lineno, end_line=node.end_lineno or node.lineno,
                symbol=symbol, detail={"tests": from_tests[node.name]},
            )
            for symbol, node in _unused_public(tree, uses)
        )
    return found
