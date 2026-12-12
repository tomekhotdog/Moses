"""ClassIndex: a class is the one its module and name say it is. Rules that
ask "is this base, or this annotation, a class of ours?" used to match bare
names, so two unrelated classes called ``Node`` became one class."""

from __future__ import annotations

import ast

from moses.commandments._ast_helpers import parse_file
from moses.commandments._class_index import ClassIndex


def _index(make_codebase, files):
    codebase = make_codebase(files)
    return ClassIndex.of(codebase), {f.relpath: f for f in codebase.files}


def _resolve(index, source, expression: str):
    return index.resolve(ast.parse(expression, mode="eval").body, source)


def test_every_class_is_listed_under_its_module_and_qualified_name(make_codebase):
    index, _ = _index(make_codebase, {
        "pkg/__init__.py": "",
        "pkg/shapes.py": """
            class Shape:
                class Meta:
                    pass

                def area(self):
                    class Local:
                        pass
                    return Local
        """,
    })
    listed = [(entry.key, entry.nested, entry.node.name) for entry in index.classes]
    assert listed == [
        (("pkg.shapes", "Shape"), False, "Shape"),
        (("pkg.shapes", "Shape.Meta"), True, "Meta"),
        (("pkg.shapes", "Shape.area.Local"), True, "Local"),
    ]
    assert index.classes[0].source.relpath == "pkg/shapes.py"


def test_two_classes_of_one_name_in_two_modules_stay_apart(make_codebase):
    index, files = _index(make_codebase, {
        "pkg/__init__.py": "",
        "pkg/tree.py": "class Node:\n    pass\n\nclass Leaf(Node):\n    pass\n",
        "pkg/graph.py": "class Node:\n    pass\n",
        "pkg/use.py": "from pkg.graph import Node\n\nclass Hub(Node):\n    pass\n",
    })
    tree_node, graph_node = ("pkg.tree", "Node"), ("pkg.graph", "Node")
    assert _resolve(index, files["pkg/tree.py"], "Node") == tree_node
    assert _resolve(index, files["pkg/use.py"], "Node") == graph_node
    assert index.bases(("pkg.tree", "Leaf")) == [tree_node]
    assert index.bases(("pkg.use", "Hub")) == [graph_node]
    assert index.subclasses(tree_node) == [("pkg.tree", "Leaf")]
    assert index.subclasses(graph_node) == [("pkg.use", "Hub")]


def test_a_class_is_found_through_an_absolute_import_in_a_src_layout(make_codebase):
    index, files = _index(make_codebase, {
        "src/pkg/__init__.py": "",
        "src/pkg/models.py": "class User:\n    pass\n",
        "src/pkg/views.py": "from pkg.models import User\nimport pkg.models\n",
    })
    views = files["src/pkg/views.py"]
    assert _resolve(index, views, "User") == ("pkg.models", "User")
    assert _resolve(index, views, "pkg.models.User") == ("pkg.models", "User")


def test_a_class_is_found_through_a_namespace_package(make_codebase):
    # `app/` has no `__init__.py`; `from app.models import Base` still names
    # the class in app/models.py, and so does a relative import climbing it.
    index, files = _index(make_codebase, {
        "app/models.py": "class Base:\n    pass\n",
        "app/api/users.py": "from app.models import Base\nimport app.models\nfrom ..models import Base as B\n",
    })
    users, base = files["app/api/users.py"], index.defined(files["app/models.py"], "Base")
    assert base is not None
    assert _resolve(index, users, "Base") == base
    assert _resolve(index, users, "app.models.Base") == base
    assert _resolve(index, users, "B") == base


def test_a_relative_import_inside_a_package_init_resolves(make_codebase):
    index, files = _index(make_codebase, {
        "pkg/__init__.py": "from .base import Thing\nfrom . import base\n",
        "pkg/base.py": "class Thing:\n    pass\n",
        "pkg/sub/__init__.py": "from ..base import Thing as Root\n",
    })
    assert _resolve(index, files["pkg/__init__.py"], "Thing") == ("pkg.base", "Thing")
    assert _resolve(index, files["pkg/__init__.py"], "base.Thing") == ("pkg.base", "Thing")
    assert _resolve(index, files["pkg/sub/__init__.py"], "Root") == ("pkg.base", "Thing")


def test_an_aliased_import_resolves_and_the_original_name_does_not(make_codebase):
    index, files = _index(make_codebase, {
        "pkg/__init__.py": "",
        "pkg/m.py": "class C:\n    pass\n",
        "pkg/use.py": "from pkg.m import C as D\nimport pkg.m as pm\n",
    })
    use = files["pkg/use.py"]
    assert _resolve(index, use, "D") == ("pkg.m", "C")
    assert _resolve(index, use, "pm.C") == ("pkg.m", "C")
    assert _resolve(index, use, "C") is None


def test_a_class_handed_on_by_a_package_is_found_where_it_is_defined(make_codebase):
    # `from pkg import Thing` names the class in pkg/base.py, not a new one.
    index, files = _index(make_codebase, {
        "pkg/__init__.py": "from .base import Thing\n",
        "pkg/base.py": "class Thing:\n    pass\n",
        "app.py": "from pkg import Thing\nimport pkg\n",
    })
    assert _resolve(index, files["app.py"], "Thing") == ("pkg.base", "Thing")
    assert _resolve(index, files["app.py"], "pkg.Thing") == ("pkg.base", "Thing")


def test_a_nested_class_is_reached_through_its_owner(make_codebase):
    index, files = _index(make_codebase, {
        "a.py": """
            class Outer:
                class Inner:
                    pass

                class Child(Inner):
                    pass
        """,
        "b.py": "from a import Outer\n",
    })
    inner = ("a", "Outer.Inner")
    assert _resolve(index, files["b.py"], "Outer.Inner") == inner
    assert _resolve(index, files["a.py"], "Outer.Inner") == inner
    # by its bare name, inside its own file, while only one class has it
    assert index.bases(("a", "Outer.Child")) == [inner]


def test_what_is_not_a_class_of_the_codebase_resolves_to_nothing(make_codebase):
    index, files = _index(make_codebase, {
        "a.py": """
            import os
            from collections import OrderedDict
            from b import helper, Missing

            class Mine(OrderedDict, os.PathLike):
                pass
        """,
        "b.py": "def helper():\n    pass\n",
    })
    source = files["a.py"]
    for expression in ("OrderedDict", "os.PathLike", "helper", "Missing", "unknown", "Mine.x", "f().x"):
        assert _resolve(index, source, expression) is None
    assert _resolve(index, source, "Mine") == ("a", "Mine")  # positive guard
    assert index.bases(("a", "Mine")) == []
    assert index.external_bases(("a", "Mine")) == ["OrderedDict", "os.PathLike"]


def test_a_subscripted_base_is_the_class_under_the_subscript(make_codebase):
    index, _ = _index(make_codebase, {
        "a.py": """
            from typing import Generic, TypeVar

            T = TypeVar("T")

            class Box(Generic[T]):
                pass

            class IntBox(Box[int]):
                pass
        """,
    })
    assert index.external_bases(("a", "Box")) == ["Generic"]
    assert index.bases(("a", "IntBox")) == [("a", "Box")]


def test_an_import_made_for_the_type_checker_still_names_the_class(make_codebase):
    # The graph ignores such an import; an annotation that uses it does mean
    # that class.
    index, files = _index(make_codebase, {
        "a.py": "from typing import TYPE_CHECKING\nif TYPE_CHECKING:\n    from b import Engine\n",
        "b.py": "class Engine:\n    pass\n",
    })
    assert _resolve(index, files["a.py"], "Engine") == ("b", "Engine")


def test_imports_that_chase_each_other_resolve_to_nothing(make_codebase):
    index, files = _index(make_codebase, {
        "a.py": "from b import Ghost\n",
        "b.py": "from a import Ghost\n",
    })
    assert _resolve(index, files["a.py"], "Ghost") is None


def test_a_class_defined_twice_is_listed_twice_and_resolved_to_the_first(make_codebase):
    index, files = _index(make_codebase, {
        "a.py": """
            class Base:
                pass

            try:
                import fast
                class Impl(Base):
                    pass
            except ImportError:
                class Impl:
                    pass
        """,
    })
    assert [entry.key for entry in index.classes] == [("a", "Base"), ("a", "Impl"), ("a", "Impl")]
    assert index.bases(("a", "Impl")) == [("a", "Base")]
    assert parse_file(files["a.py"]) is not None


def test_ancestors_are_every_class_of_the_codebase_above_nearest_first(make_codebase):
    index, _ = _index(make_codebase, {
        "a.py": """
            class Root:
                pass

            class Mixin:
                pass

            class Middle(Root):
                pass

            class Leaf(Middle, Mixin, dict):
                pass
        """,
        "loop.py": "class A(B):\n    pass\n\nclass B(A):\n    pass\n",
    })
    assert index.ancestors(("a", "Leaf")) == [("a", "Middle"), ("a", "Mixin"), ("a", "Root")]
    assert index.ancestors(("a", "Root")) == []
    # classes that name each other as bases do not parse as Python would run
    # them, but must not hang the index
    assert index.ancestors(("loop", "A")) == [("loop", "B")]


def test_an_annotation_names_the_classes_it_asks_for(make_codebase):
    index, files = _index(make_codebase, {
        "a.py": "class Engine:\n    pass\n\nclass Wheel:\n    pass\n",
    })
    source = files["a.py"]

    def asked(annotation: str):
        return index.resolve_annotation(ast.parse(annotation, mode="eval").body, source)

    engine, wheel = ("a", "Engine"), ("a", "Wheel")
    assert asked("Engine") == [engine]
    assert asked("Engine | None") == [engine]
    assert asked("Optional[Engine]") == [engine]
    assert asked("typing.Union[Engine, Wheel, int]") == [engine, wheel]
    assert asked("'Engine | None'") == [engine]
    # a collection of engines is not an engine, and neither is a broken string
    assert asked("list[Engine]") == []
    assert asked("'Engine |'") == []
    assert index.resolve_annotation(None, source) == []


def test_a_class_is_found_by_the_file_and_qualified_name_that_define_it(make_codebase):
    index, files = _index(make_codebase, {
        "pkg/__init__.py": "",
        "pkg/a.py": "class Outer:\n    class Inner:\n        def m(self):\n            pass\n",
    })
    source = files["pkg/a.py"]
    assert index.defined(source, "Outer.Inner") == ("pkg.a", "Outer.Inner")
    assert index.defined(source, "Outer.Inner.m") is None
    assert index.defined(source, "") is None


def test_the_index_of_a_codebase_is_built_once_and_rebuilt_when_its_files_change(make_codebase):
    # Three Commandments ask for it on every run; on django it takes over a second.
    codebase = make_codebase({"a.py": "class A:\n    pass\n", "b.py": "class B:\n    pass\n"})
    first = ClassIndex.of(codebase)
    assert ClassIndex.of(codebase) is first
    codebase.files = codebase.files[:1]
    assert [entry.key for entry in ClassIndex.of(codebase).classes] == [("a", "A")]
