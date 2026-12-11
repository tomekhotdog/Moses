"""Rooted module names: a module is named as Python would import it, so an
absolute import inside a ``src/`` layout, or inside a package judged on its
own, finds the module it means. The v2 graph names modules by their path from
the Codebase root and misses both."""

from __future__ import annotations

from pathlib import Path

import ast

from moses.commandments._import_graph import (
    absolute_module,
    build_graph,
    build_rooted_graph,
    rooted_imports,
    rooted_module_name,
    rooted_modules,
    source_roots,
)
from moses.models import Codebase, SourceFile


def _cb(files: dict[str, str], root: str = "/work/project") -> Codebase:
    return Codebase(
        root=Path(root),
        files=[SourceFile(path=Path(root) / rel, relpath=rel, text=text) for rel, text in files.items()],
    )


def test_a_root_is_the_directory_above_the_outermost_package():
    codebase = _cb({
        "src/pkg/__init__.py": "",
        "src/pkg/sub/__init__.py": "",
        "src/pkg/sub/a.py": "",
        "scripts/run.py": "",
        "setup.py": "",
    })
    roots = source_roots(codebase)
    assert roots == {"src", "scripts", ""}
    assert rooted_module_name("src/pkg/sub/a.py", roots) == "pkg.sub.a"
    assert rooted_module_name("src/pkg/__init__.py", roots) == "pkg"
    assert rooted_module_name("scripts/run.py", roots) == "run"
    assert rooted_module_name("setup.py", roots) == "setup"


def test_a_directory_without_an_init_inside_a_package_belongs_to_the_package():
    # flask/sansio has no __init__.py and is imported as flask.sansio.
    codebase = _cb({
        "src/pkg/__init__.py": "",
        "src/pkg/app.py": "from .sansio.app import App\n",
        "src/pkg/sansio/app.py": "from ..helpers import h\n",
        "src/pkg/helpers.py": "h = 1\n",
    })
    assert source_roots(codebase) == {"src"}
    graph = build_rooted_graph(codebase)
    assert graph["pkg.app"] == {"pkg.sansio.app"}
    assert graph["pkg.sansio.app"] == {"pkg.helpers"}


def test_a_package_at_the_top_of_a_flat_layout_has_the_empty_root():
    roots = source_roots(_cb({"pkg/__init__.py": "", "pkg/a.py": ""}))
    assert roots == {""}
    assert rooted_module_name("pkg/a.py", roots) == "pkg.a"


def test_a_codebase_that_is_itself_a_package_is_named_after_its_directory():
    # `moses src/requests`: the files import each other as `requests.…`.
    codebase = _cb({"__init__.py": "", "models.py": "", "sub/__init__.py": "", "sub/a.py": ""},
                   root="/work/src/requests")
    assert source_roots(codebase) == {".."}
    assert set(rooted_modules(codebase)) == {
        "requests", "requests.models", "requests.sub", "requests.sub.a"
    }


def test_an_absolute_import_in_a_src_layout_makes_an_edge():
    codebase = _cb({
        "src/pkg/__init__.py": "",
        "src/pkg/a.py": "from pkg.b import thing\n",
        "src/pkg/b.py": "thing = 1\n",
    })
    assert build_rooted_graph(codebase)["pkg.a"] == {"pkg.b"}
    assert build_graph(codebase)["src.pkg.a"] == set()  # what v2 sees: nothing


def test_an_absolute_import_inside_a_package_judged_on_its_own_makes_an_edge():
    codebase = _cb({
        "__init__.py": "",
        "a.py": "import requests.b\nfrom requests import c\n",
        "b.py": "",
        "c.py": "",
    }, root="/work/src/requests")
    assert build_rooted_graph(codebase)["requests.a"] == {"requests.b", "requests.c"}


def test_relative_imports_resolve_from_a_module_and_from_a_package_init():
    codebase = _cb({
        "src/pkg/__init__.py": "from .base import Thing\n",
        "src/pkg/base.py": "Thing = 1\n",
        "src/pkg/sub/__init__.py": "",
        "src/pkg/sub/c.py": "from ..base import Thing\nfrom . import d\n",
        "src/pkg/sub/d.py": "",
    })
    graph = build_rooted_graph(codebase)
    assert graph["pkg"] == {"pkg.base"}
    assert graph["pkg.sub.c"] == {"pkg.base", "pkg.sub.d"}


def test_an_import_made_only_for_the_type_checker_makes_no_edge():
    # Such an import never runs: it cannot close an import cycle, and the
    # module does not need the other one to work.
    codebase = _cb({
        "a.py": (
            "import typing\n"
            "from typing import TYPE_CHECKING\n"
            "if TYPE_CHECKING:\n"
            "    import b\n"
            "else:\n"
            "    import d\n"
            "if typing.TYPE_CHECKING:\n"
            "    from c import C\n"
            "import e\n"
        ),
        "b.py": "", "c.py": "C = 1\n", "d.py": "", "e.py": "",
    })
    assert build_rooted_graph(codebase)["a"] == {"d", "e"}
    assert build_graph(codebase)["a"] == {"b", "c", "d", "e"}  # v2 counts them all


def test_an_import_inside_a_function_is_still_a_dependency():
    codebase = _cb({"a.py": "def f():\n    import b\n    return b\n", "b.py": ""})
    assert build_rooted_graph(codebase)["a"] == {"b"}


def test_each_import_statement_is_listed_with_the_modules_it_reaches():
    codebase = _cb({"a.py": "import os\nimport b\n\nfrom c import x\n", "b.py": "", "c.py": "x = 1\n"})
    listed = [(node.lineno, sorted(targets)) for node, targets in rooted_imports(codebase)["a"]]
    assert listed == [(2, ["b"]), (4, ["c"])]


def test_two_modules_of_one_name_under_two_roots_both_stay_in_the_graph():
    codebase = _cb({
        "one/util.py": "import helper\n",
        "one/helper.py": "",
        "two/util.py": "",
    })
    graph = build_rooted_graph(codebase)
    assert len(graph) == 3
    assert graph["util"] == {"helper"}
    assert graph["./two/util.py"] == set()  # a name no import can spell


def test_a_module_and_a_package_of_one_name_under_one_root_both_stay():
    # `a.py` beside `a/__init__.py`: the second used to take the first's
    # name again and drop it from the Codebase without a word.
    for order in (["a/__init__.py", "a.py"], ["a.py", "a/__init__.py"]):
        files = {relpath: "" for relpath in order}
        modules = rooted_modules(_cb(files))
        assert sorted(source.relpath for source in modules.values()) == ["a.py", "a/__init__.py"], order
        assert modules["a"].relpath == order[0]


def test_a_file_that_does_not_parse_is_a_module_without_imports():
    codebase = _cb({"a.py": "import b\n", "b.py": "def broken(:\n"})
    assert build_rooted_graph(codebase) == {"a": {"b"}, "b": set()}


def test_a_deeply_nested_module_does_not_take_the_graph_down():
    deep = "x = " + "(" * 60 + "1" + ")" * 60 + "\n"
    nested = "".join("    " * i + "if x:\n" for i in range(80)) + "    " * 80 + "import b\n"
    codebase = _cb({"a.py": deep + nested, "b.py": ""})
    assert build_rooted_graph(codebase)["a"] == {"b"}


def test_importing_a_submodule_from_its_package_does_not_charge_the_package():
    # v2 charges both, which closes a cycle between every package that gathers
    # its modules and each module that imports a sibling through the package.
    files = {
        "pkg/__init__.py": "from . import a\n",
        "pkg/a.py": "from pkg import b\nfrom pkg import NAME\n",
        "pkg/b.py": "from . import c\n",
        "pkg/c.py": "",
    }
    graph = build_rooted_graph(_cb(files))
    assert graph["pkg.b"] == {"pkg.c"}
    assert graph["pkg.a"] == {"pkg.b", "pkg"}  # NAME lives in the package itself
    assert build_graph(_cb(files))["pkg.b"] == {"pkg", "pkg.c"}


def test_a_lone_init_file_judged_by_itself_is_named_after_its_directory():
    # `moses src/requests/__init__.py`: the loader's root is then the file.
    codebase = Codebase(
        root=Path("/work/src/requests/__init__.py"),
        files=[SourceFile(path=Path("/work/src/requests/__init__.py"), relpath="__init__.py", text="")],
    )
    assert set(rooted_modules(codebase)) == {"requests"}


def test_a_relative_import_above_the_top_package_reaches_nothing():
    # Python refuses it ("beyond top-level package"); it must not land on a
    # top-level module that happens to share the name.
    def resolved(statement: str, current: str, is_package: bool = False):
        return absolute_module(ast.parse(statement).body[0], current, is_package)

    assert resolved("from . import x", "pkg.a") == "pkg"
    assert resolved("from .. import x", "pkg.sub.a") == "pkg"
    assert resolved("from .. import x", "pkg.a") is None
    assert resolved("from ..b import y", "pkg.a") is None
    assert resolved("from .. import x", "pkg", is_package=True) is None
    assert resolved("from . import x", "pkg", is_package=True) == "pkg"
    assert resolved("from ... import x", "pkg.a") is None
    # a top-level module importing relatively lives in a namespace package
    assert resolved("from .base import x", "fields") == "base"
    assert resolved("from ..base import x", "fields") is None
    codebase = _cb({"pkg/__init__.py": "", "pkg/a.py": "from ..b import y\nfrom .c import z\n", "pkg/c.py": "", "b.py": ""})
    assert build_rooted_graph(codebase)["pkg.a"] == {"pkg.c"}
