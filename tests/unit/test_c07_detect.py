"""#7 flags housekeeping slips, one statement each, and leaves alone the two
idioms the retired v2 rule punished: wiring an object the module itself made, and
imports that exist to be re-exported."""

from __future__ import annotations

import pytest

from moses.commandments.c07_code_hygiene import CodeHygiene
from moses.engine import run


def _found(make_codebase, source, relpath="a.py"):
    codebase = make_codebase({relpath: source})
    return CodeHygiene().detect(codebase, CodeHygiene.RuleConfig())


def test_each_finding_is_one_line_named_after_what_it_is_about(make_codebase):
    source = """
        import os
        import sys

        def load(path, cache={}):
            handle = open(path)
            return eval(handle.read())

        print(sys.argv)
    """
    found = _found(make_codebase, source)
    assert [(v.reason, v.symbol, v.line, v.end_line) for v in found] == [
        ("unused_import", "os", 1, 1),
        ("dangerous_construct", "load", 4, 4),
        ("resource_unsafe", "load", 5, 5),
        ("dangerous_construct", "load", 6, 6),
        ("import_side_effect", "", 8, 8),
    ]


def test_a_missing_docstring_is_not_a_violation(make_codebase):
    # Demanding one on every public name rewards docstrings that repeat the
    # name, and on the corpus it marked the clean tier down.
    assert _found(make_codebase, "def area(width, height):\n    return width * height\n") == []


def test_wiring_an_object_the_module_made_is_not_import_time_work(make_codebase):
    source = '''
        """App wiring."""
        import logging
        from fastapi import FastAPI
        from . import users

        app = FastAPI()
        logger = logging.getLogger(__name__)
        app.include_router(users.router)
        logger.setLevel(logging.INFO)
        logging.basicConfig()
        users.router.startup()
    '''
    found = _found(make_codebase, source)
    assert [(v.reason, v.line) for v in found] == [
        ("import_side_effect", 10),  # a call on an imported module does work
        ("import_side_effect", 11),
    ]


def test_an_import_that_is_exported_is_used(make_codebase):
    source = '''
        """Public names."""
        from .core import Engine, Session, helper
        from .errors import Failure as Failure
        from .extra import more

        __all__ = ["Engine"]
        __all__ += ["Session"]
    '''
    found = _found(make_codebase, source, relpath="api.py")
    assert [(v.reason, v.symbol) for v in found] == [
        ("unused_import", "helper"),
        ("unused_import", "more"),
    ]


def test_no_source_file_is_not_measured(make_codebase):
    assert _found(make_codebase, "def broken(:\n") is None
    assert _found(make_codebase, "import os\n", relpath="tests/test_a.py") is None


def test_the_hygiene_tablet_charges_one_statement_per_finding(tmp_path):
    (tmp_path / "a.py").write_text('"""Doc."""\nimport os\nX = 1\nY = 2\n', encoding="utf-8")
    (tablet,) = [t for t in run(tmp_path).tablets if t.name == "Hygiene"]
    assert tablet.flagged_share == pytest.approx(1 / 3)  # the import, of three statements


def test_registration_is_wiring_and_running_is_work(make_codebase):
    source = '''
        """Wiring."""
        from django.contrib import admin
        from .signals import saved

        class Lookup:
            pass

        app, worker = make()
        log: Logger = make_logger()
        Lookup.register_lookup(Exact)
        admin.site.register(Lookup)
        saved.connect(on_saved)
        worker.add_task(tidy)
        log.setLevel(10)
        app.run()
        worker.start()
        conn = connect()
        conn.execute("DROP TABLE x")
    '''
    found = _found(make_codebase, source)
    assert [(v.reason, v.line) for v in found] == [
        ("import_side_effect", 15),  # app.run()
        ("import_side_effect", 16),  # worker.start()
        ("import_side_effect", 18),  # conn.execute(…)
    ]


def test_names_added_to_all_by_a_call_are_exported(make_codebase):
    source = '''
        """Public names."""
        from .core import Engine, Session, helper

        __all__ = []
        __all__.extend(["Engine"])
        __all__.append("Session")
    '''
    found = _found(make_codebase, source, relpath="api.py")
    assert [(v.reason, v.symbol) for v in found] == [("unused_import", "helper")]


def test_a_type_alias_is_a_definition_not_import_time_work(make_codebase):
    # A `type` statement binds a name and evaluates its value lazily, when the
    # alias is first asked for it: it does less at import than the plain
    # assignment beside it, so flagging it charged typed code for typing.
    source = '''
        """Aliases."""
        from typing import Literal

        type Granularity = Literal["region", "split"]
        type Pair[T] = tuple[T, T]
        DEFAULT = "region"
        print(DEFAULT)
    '''
    found = _found(make_codebase, source)
    assert [(v.reason, v.line) for v in found] == [("import_side_effect", 7)]  # print(…)
