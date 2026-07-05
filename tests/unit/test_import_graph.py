"""The in-codebase import graph: module naming, edge resolution, SCCs."""

from __future__ import annotations

from pathlib import Path

from moses.commandments._import_graph import build_graph, cycles, module_files, module_name
from moses.models import Codebase, SourceFile


def _cb(files: dict[str, str]) -> Codebase:
    return Codebase(
        root=Path("."),
        files=[SourceFile(path=Path(rel), relpath=rel, text=text) for rel, text in files.items()],
    )


def test_module_names():
    assert module_name("pkg/mod.py") == "pkg.mod"
    assert module_name("pkg/__init__.py") == "pkg"
    assert module_name("top.py") == "top"


def test_module_files_maps_module_to_relpath():
    mapping = module_files(_cb({"pkg/__init__.py": "", "pkg/a.py": "X = 1\n"}))
    assert mapping == {"pkg": "pkg/__init__.py", "pkg.a": "pkg/a.py"}


def test_absolute_import_edge():
    g = build_graph(_cb({"pkg/a.py": "import pkg.b\n", "pkg/b.py": "X = 1\n", "pkg/__init__.py": ""}))
    assert "pkg.b" in g["pkg.a"]


def test_relative_import_edges():
    g = build_graph(_cb({
        "pkg/__init__.py": "",
        "pkg/a.py": "from . import b\nfrom .b import thing\n",
        "pkg/b.py": "thing = 1\n",
        "pkg/sub/__init__.py": "",
        "pkg/sub/c.py": "from ..b import thing\n",
    }))
    assert "pkg.b" in g["pkg.a"]
    assert "pkg.b" in g["pkg.sub.c"]


def test_external_imports_ignored():
    g = build_graph(_cb({"a.py": "import os\nfrom collections import Counter\n"}))
    assert g["a"] == set()


def test_from_import_of_name_targets_module():
    # `from pkg.b import thing` where thing is a NAME inside pkg/b.py -> edge to pkg.b
    g = build_graph(_cb({"pkg/__init__.py": "", "pkg/a.py": "from pkg.b import thing\n", "pkg/b.py": "thing = 1\n"}))
    assert "pkg.b" in g["pkg.a"]


def test_two_cycle_detected():
    g = build_graph(_cb({"a.py": "import b\n", "b.py": "import a\n"}))
    assert cycles(g) == [{"a", "b"}]


def test_chain_is_acyclic():
    g = build_graph(_cb({"a.py": "import b\n", "b.py": "import c\n", "c.py": "X = 1\n"}))
    assert cycles(g) == []


def test_relative_import_inside_package_init():
    # In a package's __init__, one dot means the package itself — the
    # registry idiom `from .base import X` must produce pkg -> pkg.base.
    g = build_graph(_cb({
        "pkg/__init__.py": "from .base import Thing\n",
        "pkg/base.py": "Thing = 1\n",
    }))
    assert "pkg.base" in g["pkg"]


def test_relative_import_inside_nested_package_init():
    # In pkg/sub/__init__.py, two dots mean pkg.
    g = build_graph(_cb({
        "pkg/__init__.py": "",
        "pkg/b.py": "X = 1\n",
        "pkg/sub/__init__.py": "from ..b import X\n",
    }))
    assert "pkg.b" in g["pkg.sub"]


def test_root_level_init_resolves_children():
    # Judging a package directory directly: relpath "__init__.py" -> module "".
    g = build_graph(_cb({
        "__init__.py": "from .base import Thing\n",
        "base.py": "Thing = 1\n",
    }))
    assert "base" in g[""]
