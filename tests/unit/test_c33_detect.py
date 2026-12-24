"""#33 flags code that cannot run or that nothing uses. It still has to be
read, kept compiling and carried through every refactoring."""

from __future__ import annotations

import pytest

from moses.commandments.c33_dead_code import DeadCode
from moses.config import Config
from moses.engine import run


def _found(make_codebase, files):
    if isinstance(files, str):
        files = {"a.py": files}
    found = DeadCode().detect(make_codebase(files), DeadCode.RuleConfig())
    return found if found is None else [(v.reason, v.symbol, v.line, v.end_line) for v in found]


def test_statements_after_an_exit_are_flagged_as_one_run(make_codebase):
    source = """
        def f(xs):
            for x in xs:
                if x:
                    continue
                    log(x)
                break
            return 1
            cleanup()
            return 2
    """
    assert _found(make_codebase, source) == [
        ("unreachable", "f", 5, 5),
        ("unreachable", "f", 8, 9),
    ]


def test_a_yield_after_a_raise_makes_a_generator_and_is_left_alone(make_codebase):
    source = """
        class Stream:
            def __iter__(self):
                raise NotImplementedError("no body")
                yield b""
    """
    assert _found(make_codebase, source) == []


def test_a_private_definition_nothing_refers_to_is_flagged_whole(make_codebase):
    files = {
        "a.py": """
            def _used():
                return 1

            def _used_elsewhere():
                return 2

            def _recursive(n):
                return _recursive(n - 1) if n else 0

            class _Orphan:
                pass

            def public():
                return _used()
        """,
        "b.py": """
            from a import _used_elsewhere

            X = _used_elsewhere()
        """,
    }
    assert _found(make_codebase, files) == [
        ("unused_private", "_recursive", 7, 8),
        ("unused_private", "_Orphan", 10, 11),
    ]


def test_a_private_name_reached_by_decorator_or_by_string_is_in_use(make_codebase):
    source = """
        @register
        def _handler():
            return 1

        def _exported():
            return 2

        __all__ = ["_exported"]
    """
    assert _found(make_codebase, source) == []


def test_an_ignored_parameter_is_flagged_when_the_function_owns_its_signature(make_codebase):
    source = """
        def area(width, height, unit):
            return width * height

        def run():
            return area(2, 3, "cm")
    """
    assert _found(make_codebase, source) == [("unused_parameter", "area", 1, 1)]
    found = DeadCode().detect(make_codebase({"a.py": source}), DeadCode.RuleConfig())
    assert found[0].detail == {"parameter": "unit"}


def test_a_signature_somebody_else_dictates_is_left_alone(make_codebase):
    source = """
        def on_done(future, context):      # handed on as a callback
            return future.result()

        def api(request, legacy_flag):     # never called here: its callers are elsewhere
            return request.body

        def stub(a, b):
            raise NotImplementedError

        def keeps(a, _unused, *args, **kwargs):
            return a

        def reads_frame(a, b):
            return dict(locals())

        class Handler:
            def handle(self, request, extra):
                return request

        def run(pool):
            pool.submit(work).add_done_callback(on_done)
            return stub(1, 2), keeps(1, 2), reads_frame(1, 2), Handler().handle(1, 2)
    """
    assert _found(make_codebase, source) == []


def test_no_parsable_file_is_not_measured(make_codebase):
    assert _found(make_codebase, "def broken(:\n") is None


def test_dead_code_reaches_the_hygiene_tablet(tmp_path):
    (tmp_path / "a.py").write_text(
        '"""Doc."""\n\n\ndef _f():\n    return 1\n    x = 2\n', encoding="utf-8"
    )
    (tablet,) = [t for t in run(tmp_path).tablets if t.name == "Hygiene"]
    rows = {row["number"]: row["violation_count"] for row in tablet.commandments}
    assert rows[33] == 2  # unused_private and unreachable
    assert tablet.flagged_share == 1.0


def test_a_method_of_the_same_name_does_not_make_a_function_called(make_codebase):
    # check_password(environ, …) is shaped by its caller outside the Codebase;
    # user.check_password(…) elsewhere says nothing about it.
    source = """
        def check_password(environ, username, password):
            return lookup(username).verify(password)

        def login(user, password):
            return user.check_password(password)
    """
    assert _found(make_codebase, source) == []


def test_a_parameter_that_is_updated_in_place_is_read(make_codebase):
    source = """
        def fill(out, extra):
            out += extra

        def run():
            fill([], [1])
    """
    assert _found(make_codebase, source) == []


def test_a_function_that_returns_a_constant_is_a_stub(make_codebase):
    # The null twin of a real implementation keeps the real signature.
    source = """
        def check_for_language(lang_code):
            return True

        def run():
            return check_for_language("en")
    """
    assert _found(make_codebase, source) == []


def test_dead_code_inside_dead_code_is_reported_once(make_codebase):
    source = """
        def f():
            return 1
            def g():
                return 2
                x = 1
    """
    assert _found(make_codebase, source) == [("unreachable", "f", 3, 5)]


def test_a_placeholder_after_an_exit_is_not_dead_code(make_codebase):
    source = """
        def f():
            raise NotImplementedError
            pass

        def g():
            return 1
            ...
    """
    assert _found(make_codebase, source) == []


def test_a_private_name_inside_a_string_annotation_is_in_use(make_codebase):
    source = """
        class _Row:
            pass

        def rows() -> "list[_Row]":
            return []
    """
    assert _found(make_codebase, source) == []


# An Application: a service, a command-line tool, anything no other code
# imports. Its public names have no callers outside the Codebase, so a public
# name that no source refers to is as dead as a private one. Tests do not
# count as uses: a feature scaffolded with tests and never wired in looks
# alive to a reader of the tests and does nothing for anyone else.

APPLICATION = DeadCode.RuleConfig(application=True)


def _found_in_application(make_codebase, files):
    found = DeadCode().detect(make_codebase(files), APPLICATION)
    return [(v.reason, v.file, v.symbol, v.line, v.end_line, v.detail) for v in found]


SCAFFOLDED = {
    "app/__init__.py": "",
    "app/__main__.py": """
        from app.service import Ledger, handle

        handle(1)
        Ledger().total()
    """,
    "app/service.py": """
        def handle(order):
            return order

        def report(orders):
            return len(orders)

        def forgotten():
            return 0

        class Ledger:
            def total(self):
                return 0

            def export(self):
                return []
    """,
    "tests/test_service.py": """
        from app import service

        def test_report():
            assert service.report([1]) == 1

        def test_export():
            assert service.Ledger().export() == []
    """,
}


def test_an_application_s_public_name_only_tests_use_is_dead(make_codebase):
    assert _found_in_application(make_codebase, SCAFFOLDED) == [
        ("unused_public", "app/service.py", "report", 4, 5, {"tests": 1}),
        ("unused_public", "app/service.py", "forgotten", 7, 8, {"tests": 0}),
        ("unused_public", "app/service.py", "Ledger.export", 14, 15, {"tests": 1}),
    ]


def test_a_library_s_public_names_are_its_api_so_the_default_leaves_them_alone(make_codebase):
    found = DeadCode().detect(make_codebase(SCAFFOLDED), DeadCode.RuleConfig())
    assert [v for v in found if v.reason in {"unused_public", "orphan_module"}] == []


def test_a_public_name_reached_from_outside_python_or_by_contract_is_in_use(make_codebase, tmp_path):
    (tmp_path / "pyproject.toml").write_text(
        '[project.scripts]\nserve = "app.api:main"\n', encoding="utf-8"
    )
    files = {
        "app/__init__.py": "",
        "app/core.py": """
            def used():
                return 0
        """,
        "app/api.py": """
            from framework import Base, route

            from app.core import used

            __all__ = ["listed", "Handler", "Point"]

            @route("/health")
            def health():
                return used()

            def listed():
                return 1

            def main():
                return 2

            def __getattr__(name):
                raise AttributeError(name)

            class Handler(Base):
                def on_event(self):
                    return 2

            class Point:
                def __eq__(self, other):
                    return True
        """,
    }
    assert _found_in_application(make_codebase, files) == []


def test_a_dead_class_is_flagged_once_not_once_per_method(make_codebase):
    files = {
        "app/__init__.py": "",
        "app/__main__.py": "import app.dead\n",
        "app/dead.py": """
            class Dead:
                def method(self):
                    return 3
        """,
    }
    # The module is imported, so it is no orphan; nothing names the class.
    assert _found_in_application(make_codebase, files) == [
        ("unused_public", "app/dead.py", "Dead", 1, 3, {"tests": 0}),
    ]


def test_a_module_of_a_package_nothing_imports_is_an_orphan(make_codebase):
    files = {
        "pkg/__init__.py": "",
        "pkg/metrics.py": """
            LOGGER = "pkg.metrics"

            def record():
                return LOGGER
        """,
        "tests/test_metrics.py": """
            from pkg import metrics

            def test_record():
                assert metrics.record() == 0
        """,
    }
    # The test's import is no use, nor is the module naming itself. Only the
    # module is reported: its unused functions are part of it.
    assert _found_in_application(make_codebase, files) == [
        ("orphan_module", "pkg/metrics.py", "", 1, 4, {}),
    ]


def test_a_module_loaded_lazily_by_name_or_run_as_a_script_is_no_orphan(make_codebase):
    files = {
        "pkg/__init__.py": "",
        "pkg/__main__.py": """
            from pkg import cli

            cli.main()
        """,
        "pkg/cli.py": """
            import importlib

            def main():
                from pkg import lazy
                plugin = importlib.import_module("pkg.plugins.slack")
                return lazy.run(), plugin.send()
        """,
        "pkg/lazy.py": """
            def run():
                return 1
        """,
        "pkg/plugins/__init__.py": "",
        "pkg/plugins/slack.py": """
            def send():
                return 1
        """,
        "pkg/tool.py": """
            def go():
                return 1

            if __name__ == "__main__":
                go()
        """,
        "scripts/once.py": "print('outside any package')\n",
    }
    assert _found_in_application(make_codebase, files) == []


def test_an_application_s_dead_code_is_charged_by_statements_from_its_configuration(tmp_path):
    for relpath, text in {
        "pyproject.toml": "[tool.moses.rules.C33]\napplication = true\n",
        "app/__init__.py": "",
        "app/__main__.py": "from app.service import handle\n\nhandle()\n",
        "app/service.py": (
            '"""Doc."""\n\n\ndef handle():\n    return 1\n\n\ndef report():\n    return 2\n'
        ),
        "tests/test_service.py": (
            "from app.service import report\n\n\ndef test_report():\n    assert report() == 2\n"
        ),
    }.items():
        (tmp_path / relpath).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / relpath).write_text(text, encoding="utf-8")

    verdict = run(tmp_path, Config.discover(tmp_path))
    (tablet,) = [t for t in verdict.tablets if t.name == "Hygiene"]
    (row,) = [row for row in tablet.commandments if row["number"] == 33]
    assert row["flagged_share"] == pytest.approx(2 / 6, abs=1e-4)  # def and return, of six statements
    (dead,) = [v for v in verdict.violations if v.commandment == 33]
    assert (dead.symbol, dead.detail) == ("report", {"tests": 2})  # the test file is seen
    assert not [v for v in run(tmp_path).violations if v.commandment == 33]


def test_a_module_and_function_named_only_by_a_launch_file_are_in_use(make_codebase, tmp_path):
    # A service is started by a command line no Python imports: the server
    # imports the module and looks up the name after the colon.
    (tmp_path / "Dockerfile").write_text(
        'FROM python:3.12\nCMD ["uvicorn", "app.main:serve", "--port", "80"]\n', encoding="utf-8"
    )
    files = {
        "app/__init__.py": "",
        "app/main.py": """
            def serve(scope):
                return scope
        """,
    }
    assert _found_in_application(make_codebase, files) == []


def test_a_module_a_framework_loads_by_its_file_name_is_no_orphan(make_codebase):
    # Django imports admin.py, models.py and migrations of every installed
    # app by convention; INSTALLED_APPS names the app, never the module.
    files = {
        "shop/__init__.py": "",
        "shop/admin.py": "REGISTERED = []\n",
        "shop/models.py": "FIELDS = []\n",
        "shop/migrations/__init__.py": "",
        "shop/migrations/0001_initial.py": "OPERATIONS = []\n",
        "shop/pricing.py": "RATE = 1\n",
        "site/settings.py": 'INSTALLED_APPS = ["shop"]\n',
    }
    assert _found_in_application(make_codebase, files) == [
        ("orphan_module", "shop/pricing.py", "", 1, 1, {}),
    ]


def test_a_launch_file_linked_from_outside_the_tree_names_nothing(make_codebase, tmp_path):
    # The tree may be untrusted: a link must not let text outside it judge it.
    outside = tmp_path.parent / f"{tmp_path.name}-outside"
    outside.mkdir()
    (outside / "Dockerfile").write_text('CMD ["uvicorn", "app.main:serve"]\n', encoding="utf-8")
    (tmp_path / "Dockerfile").symlink_to(outside / "Dockerfile")
    files = {
        "app/__init__.py": "",
        "app/main.py": """
            def serve(scope):
                return scope
        """,
    }
    assert _found_in_application(make_codebase, files) == [
        ("orphan_module", "app/main.py", "", 1, 2, {}),
    ]
