"""#26 flags what no test speaks for: a source module that no test imports,
and a test that asserts nothing. A test-free Codebase must score 0 on the
Tests Tablet, never escape it (design invariant 6)."""

from __future__ import annotations

import textwrap

import pytest

from moses.commandments.c26_test_health import RuleConfig, TestHealth
from moses.config import Config
from moses.tablets import judge_tablets, statement_share

TWO_FUNCTIONS = """
    def add(a, b):
        return a + b

    def sub(a, b):
        return a - b
"""


def _detect(make_codebase, files):
    return TestHealth().detect(make_codebase(files), RuleConfig())


def _untested(make_codebase, files):
    found = _detect(make_codebase, files)
    return sorted(v.file for v in found if v.reason == "untested_module")


def _assertion_free(make_codebase, files):
    found = _detect(make_codebase, files)
    return sorted(v.symbol for v in found if v.reason == "no_assertions")


def _tests_tablet(codebase):
    results, _violations = judge_tablets(codebase, Config())
    (tablet,) = [t for t in results if t.name == "Tests"]
    return tablet


# --- untested_module ---------------------------------------------------------


def test_a_module_no_test_imports_is_flagged_whole(make_codebase):
    # No test speaks for any statement of it: the module is the evidence.
    found = _detect(make_codebase, {
        "calc.py": '"""Arithmetic."""\n' + textwrap.dedent(TWO_FUNCTIONS).lstrip("\n"),
        "other.py": "x = 1\n",
        "tests/test_other.py": "from other import x\n\ndef test_x():\n    assert x == 1\n",
    })
    assert [(v.reason, v.file, v.line, v.end_line, v.symbol, v.column) for v in found] == [
        ("untested_module", "calc.py", 1, 6, "", None)
    ]


def test_an_untested_module_beside_a_tested_sibling(make_codebase):
    assert _untested(make_codebase, {
        "pkg/__init__.py": "",
        "pkg/tested.py": TWO_FUNCTIONS,
        "pkg/untested.py": TWO_FUNCTIONS,
        "tests/test_pkg.py": "from pkg.tested import add\n\ndef test_add():\n    assert add(1, 2) == 3\n",
    }) == ["pkg/untested.py"]


def test_a_src_layout_resolves_to_the_package(make_codebase):
    # `from pkg.a import f` names the package as Python imports it, not by
    # its path from the repository root (`src.pkg.a`).
    assert _untested(make_codebase, {
        "src/pkg/__init__.py": "",
        "src/pkg/a.py": TWO_FUNCTIONS,
        "src/pkg/b.py": TWO_FUNCTIONS,
        "tests/test_a.py": "from pkg.a import add\n\ndef test_add():\n    assert add(1, 2) == 3\n",
    }) == ["src/pkg/b.py"]


def test_relative_imports_from_a_test_package_reach_the_source(make_codebase):
    assert _untested(make_codebase, {
        "pkg/__init__.py": "",
        "pkg/a.py": TWO_FUNCTIONS,
        "pkg/b.py": TWO_FUNCTIONS,
        "pkg/tests/__init__.py": "",
        "pkg/tests/test_a.py": "from ..a import add\n\ndef test_add():\n    assert add(1, 2) == 3\n",
    }) == ["pkg/b.py"]


def test_a_namespace_package_is_tested_by_the_tests_that_import_it(make_codebase):
    # Services lay out `app/` without `__init__.py` and their tests import
    # `app.core`; reading such a test as importing nothing scored a tested
    # service 0 on the Tests Tablet.
    assert _untested(make_codebase, {
        "app/core.py": TWO_FUNCTIONS,
        "app/api/v1/routes.py": TWO_FUNCTIONS,
        "app/api/v1/unused.py": TWO_FUNCTIONS,
        "tests/test_app.py": (
            "from app.core import add\nimport app.api.v1.routes\n\n"
            "def test_add():\n    assert add(1, 2) == app.api.v1.routes.sub(5, 2)\n"
        ),
    }) == ["app/api/v1/unused.py"]


def test_a_name_handed_on_by_a_package_inside_a_namespace_package_tests_its_module(make_codebase):
    # `from google.cloud.storage import Blob`: one hop of re-export, with
    # the package reached through the namespace above it.
    assert _untested(make_codebase, {
        "src/google/cloud/storage/__init__.py": "from .blob import Blob\n",
        "src/google/cloud/storage/blob.py": "class Blob:\n    def size(self):\n        return 1\n",
        "tests/test_blob.py": "from google.cloud.storage import Blob\n\ndef test_size():\n    assert Blob().size() == 1\n",
    }) == []


def test_a_tested_namespace_package_scores_the_tests_tablet_as_a_regular_one(tmp_path):
    # The reported case, through `moses.judge` and a declared `tests` glob.
    from moses import judge

    for relpath, text in {
        "pyproject.toml": '[tool.moses]\ntests = ["tests"]\n',
        "app/core.py": "def price(amount):\n    return amount * 2\n",
        "tests/test_core.py": "from app.core import price\n\n\ndef test_price():\n    assert price(2) == 4\n",
    }.items():
        (tmp_path / relpath).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / relpath).write_text(text, encoding="utf-8")
    verdict = judge(tmp_path)
    assert [v.file for v in verdict.violations if v.commandment == 26] == []
    assert [t.score for t in verdict.tablets if t.name == "Tests"] == [100.0]


REEXPORTING = {
    "pkg/__init__.py": "from .sessions import Session\nfrom .api import get\n",
    "pkg/sessions.py": "class Session:\n    def send(self):\n        return 1\n",
    "pkg/api.py": "from .sessions import Session\n\ndef get():\n    return Session().send()\n",
}


def test_a_name_imported_from_the_package_tests_the_module_that_defines_it(make_codebase):
    # `from requests import Session` tests `requests.sessions`: one hop of
    # re-export through the package's `__init__`.
    test = "from pkg import Session\n\ndef test_send():\n    assert Session().send() == 1\n"
    assert _untested(make_codebase, {**REEXPORTING, "tests/test_s.py": test}) == ["pkg/api.py"]


def test_a_name_reached_as_an_attribute_of_the_package_counts_the_same(make_codebase):
    test = "import pkg\n\ndef test_send():\n    assert pkg.Session().send() == 1\n"
    assert _untested(make_codebase, {**REEXPORTING, "tests/test_s.py": test}) == ["pkg/api.py"]


def test_a_name_handed_on_by_a_star_import_tests_the_module_that_exports_it(make_codebase):
    # httpx's `__init__` is `from ._client import *` and the like: a module
    # with `__all__` exports what it lists, one without it its public names.
    files = {
        "pkg/__init__.py": "from ._client import *\nfrom ._models import *\nfrom ._urls import *\n",
        "pkg/_client.py": "__all__ = ['Client']\n\nclass Client:\n    pass\n\nclass Hidden:\n    pass\n",
        "pkg/_models.py": "class Request:\n    pass\n\ndef _private():\n    return 1\n",
        "pkg/_urls.py": "class URL:\n    pass\n",
        "tests/test_s.py": """
            import pkg
            from pkg import Request

            def test_client():
                assert pkg.Client() and Request() and pkg.Hidden and pkg._private
        """,
    }
    assert _untested(make_codebase, files) == ["pkg/_urls.py"]
    files["tests/test_s.py"] = "import pkg\n\ndef test_hidden():\n    assert pkg.Hidden and pkg._private\n"
    assert _untested(make_codebase, files) == ["pkg/_client.py", "pkg/_models.py", "pkg/_urls.py"]


RE_EXPORT_CHAIN = {
    "pkg/__init__.py": "from .mid import f\n",
    "pkg/mid.py": "from .core import f\n\ndef g():\n    return f()\n",
    "pkg/core.py": "def f():\n    return 1\n",
    # a second importer of `core`, so only the chain can speak for it
    "pkg/other.py": "from .core import f\n\ndef h():\n    return f()\n",
}


def test_a_re_export_chain_is_followed_to_the_module_that_defines_the_name(make_codebase):
    # The package hands on `f` from `mid`, which has it from `core`: the test
    # calls the code in `core`. Stopping one hop short sent an agent to write
    # a direct test of `core` for a function a test already checks.
    test = "from pkg import f\n\ndef test_f():\n    assert f() == 1\n"
    assert _untested(make_codebase, {**RE_EXPORT_CHAIN, "tests/test_f.py": test}) == ["pkg/other.py"]


def test_a_name_taken_from_a_plain_module_is_followed_too(make_codebase):
    # Re-export is not a package's privilege: `from pkg.mid import f` runs
    # `core.f` all the same.
    test = "from pkg.mid import f\n\ndef test_f():\n    assert f() == 1\n"
    assert _untested(make_codebase, {**RE_EXPORT_CHAIN, "tests/test_f.py": test}) == ["pkg/other.py"]


def test_a_renamed_re_export_is_followed_by_its_original_name(make_codebase):
    # `from .core import f as run` hands on `run`; in `core` it is `f`.
    files = {
        **RE_EXPORT_CHAIN,
        "pkg/__init__.py": "from .mid import run\n",
        "pkg/mid.py": "from .core import f as run\n",
    }
    test = "from pkg import run\n\ndef test_run():\n    assert run() == 1\n"
    assert _untested(make_codebase, {**files, "tests/test_run.py": test}) == ["pkg/other.py"]


def test_a_cycle_of_re_exports_ends(make_codebase):
    # Two modules that hand a name to each other must not hang the rule;
    # both are on the chain the test reaches.
    files = {
        "a.py": "from b import f\n\ndef g():\n    return 1\n",
        "b.py": "from a import f\n\ndef h():\n    return 2\n",
        # a second importer of `b`, so only the chain can speak for it
        "c.py": "import b\n" + textwrap.dedent(TWO_FUNCTIONS),
        "tests/test_a.py": "from a import f, g\n\ndef test_g():\n    assert g() == 1\n",
    }
    assert _untested(make_codebase, files) == ["c.py"]


# --- a module folds into its sole importer ------------------------------------

SERVICE = {
    "app.py": "import routes_users\n\ndef create_app():\n    return routes_users.router\n",
    "routes_users.py": "router = object()\n\ndef list_users():\n    return []\n",
}
TEST_OF_APP = "from app import create_app\n\ndef test_app():\n    assert create_app()\n"


def test_a_module_only_one_tested_module_imports_is_tested_through_it(make_codebase):
    # A router wired into the app factory is the app's helper, as a function
    # only one function uses is (#12's folding): the app's tests run it.
    # Demanding a direct test of it sent agents to write duplicate tests.
    assert _untested(make_codebase, {**SERVICE, "tests/test_app.py": TEST_OF_APP}) == []


def test_a_chain_of_sole_importers_folds_all_the_way(make_codebase):
    # app -> a -> b, each the only importer of the next: a facade over a core.
    files = {
        "app.py": "import a\n\ndef run():\n    return a.go()\n",
        "a.py": "import b\n\ndef go():\n    return b.work()\n",
        "b.py": "def work():\n    return 1\n",
        "tests/test_app.py": "from app import run\n\ndef test_run():\n    assert run() == 1\n",
    }
    assert _untested(make_codebase, files) == []


def test_a_module_two_modules_import_is_not_tested_by_one_of_them(make_codebase):
    # Shared code is no one's helper: the test of `app` says nothing about
    # what `worker` relies on.
    files = {
        "app.py": "import shared\n\ndef run():\n    return shared.f()\n",
        "worker.py": "import shared\n\ndef work():\n    return shared.f()\n",
        "shared.py": "def f():\n    return 1\n",
        "tests/test_app.py": "from app import run\n\ndef test_run():\n    assert run() == 1\n",
    }
    assert _untested(make_codebase, files) == ["shared.py", "worker.py"]


def test_the_helper_of_an_untested_module_stays_untested(make_codebase):
    # Folding passes on a test; it does not invent one.
    files = {**SERVICE, "other.py": TWO_FUNCTIONS,
             "tests/test_other.py": "from other import add\n\ndef test_add():\n    assert add(1, 2) == 3\n"}
    assert _untested(make_codebase, files) == ["app.py", "routes_users.py"]


def test_a_package_init_is_no_importer_to_fold_into(make_codebase):
    # Every module a package gathers has its `__init__` as importer; folding
    # into it would make `import pkg` test the whole package.
    files = {
        "pkg/__init__.py": "from . import sub\n",
        "pkg/sub.py": TWO_FUNCTIONS,
        "tests/test_pkg.py": "import pkg\n\ndef test_pkg():\n    assert pkg\n",
    }
    assert _untested(make_codebase, files) == ["pkg/sub.py"]


def test_an_idle_test_file_folds_nothing_in(make_codebase):
    # A test file whose tests assert nothing speaks for nothing it imports,
    # nor for what those modules import.
    idle = "from app import create_app\n\ndef test_app():\n    create_app()\n"
    files = {**SERVICE, "other.py": TWO_FUNCTIONS, "tests/test_app.py": idle,
             "tests/test_other.py": "from other import add\n\ndef test_add():\n    assert add(1, 2) == 3\n"}
    assert _untested(make_codebase, files) == ["app.py", "routes_users.py"]


def test_importing_the_top_package_does_not_test_everything_it_imports(make_codebase):
    test = "import pkg\n\ndef test_it():\n    assert pkg\n"
    assert _untested(make_codebase, {**REEXPORTING, "tests/test_s.py": test}) == [
        "pkg/api.py", "pkg/sessions.py"
    ]


def test_imports_inside_tests_and_fixtures_and_import_module_count(make_codebase):
    files = {
        "a.py": TWO_FUNCTIONS,
        "b.py": TWO_FUNCTIONS,
        "c.py": TWO_FUNCTIONS,
        "d.py": TWO_FUNCTIONS,
        "tests/test_all.py": """
            import importlib
            import pytest

            @pytest.fixture
            def b_module():
                import b
                return b

            def test_a():
                from a import add
                assert add(1, 2) == 3

            def test_c():
                c = importlib.import_module("c")
                assert c.add(1, 2) == 3
        """,
    }
    assert _untested(make_codebase, files) == ["d.py"]


def test_an_import_for_the_type_checker_tests_nothing(make_codebase):
    test = """
        from typing import TYPE_CHECKING
        from a import add

        if TYPE_CHECKING:
            from b import sub

        def test_add():
            assert add(1, 2) == 3
    """
    assert _untested(make_codebase, {"a.py": TWO_FUNCTIONS, "b.py": TWO_FUNCTIONS,
                                     "tests/test_a.py": test}) == ["b.py"]


TESTED_A = "from pkg.a import add\n\ndef test_add():\n    assert add(1, 2) == 3\n"


@pytest.mark.parametrize(
    "relpath, text",
    [
        ("pkg/__init__.py", "'''The package.'''\nfrom .a import add\n__all__ = ['add']\n"),
        ("pkg/__main__.py", "from .a import add\nprint(add(1, 2))\n"),
        ("pkg/conftest.py", "import pytest\n\n@pytest.fixture\ndef two():\n    return 2\n"),
    ],
)
def test_modules_with_nothing_to_test_are_left_alone(make_codebase, relpath, text):
    # A package of re-exports, an entry point and test configuration hold no
    # behaviour a test would import them for.
    files = {"pkg/__init__.py": "", "pkg/a.py": TWO_FUNCTIONS, relpath: text, "tests/test_a.py": TESTED_A}
    assert _untested(make_codebase, files) == []


def test_a_package_init_with_code_of_its_own_is_judged(make_codebase):
    files = {
        "pkg/__init__.py": "from .a import add\n\ndef twice(x):\n    return add(x, x)\n",
        "pkg/a.py": TWO_FUNCTIONS,
        "tests/test_a.py": TESTED_A,
    }
    assert _untested(make_codebase, files) == ["pkg/__init__.py"]


def test_a_module_with_no_statements_is_not_flagged(make_codebase):
    files = {"a.py": TWO_FUNCTIONS, "notes.py": "# nothing yet\n'''Only a docstring.'''\n",
             "tests/test_x.py": "def test_x():\n    assert True\n"}
    assert _untested(make_codebase, files) == ["a.py"]


# --- the Tablet ---------------------------------------------------------------


def test_a_test_free_codebase_has_every_module_flagged_and_scores_zero(make_codebase):
    # Invariant 6. Nothing is exempt when there is no test at all: even a
    # package of re-exports is something no test speaks for.
    codebase = make_codebase({
        "pkg/__init__.py": "from .a import add\n__all__ = ['add']\n",
        "pkg/a.py": TWO_FUNCTIONS,
        "pkg/__main__.py": "from .a import add\nprint(add(1, 2))\n",
    })
    found = TestHealth().detect(codebase, RuleConfig())
    assert sorted(v.file for v in found) == ["pkg/__init__.py", "pkg/__main__.py", "pkg/a.py"]
    assert statement_share(found, codebase.files) == 1.0
    tablet = _tests_tablet(codebase)
    assert tablet.status == "measured" and tablet.flagged_share == 1.0 and tablet.score == 0.0


def test_a_test_file_without_a_test_does_not_make_a_codebase_tested(make_codebase):
    codebase = make_codebase({
        "pkg/__init__.py": "from .a import add\n",
        "pkg/a.py": TWO_FUNCTIONS,
        "tests/helpers.py": "from pkg.a import add\n",
    })
    found = TestHealth().detect(codebase, RuleConfig())
    assert sorted(v.file for v in found) == ["pkg/__init__.py", "pkg/a.py"]


def test_a_tests_only_codebase_has_nothing_to_test(make_codebase):
    # The Tablet judges source code no test speaks for; with no source there is
    # none. A lazy test is still reported.
    codebase = make_codebase({
        "tests/test_a.py": "def test_good():\n    assert 1 + 1 == 2\n\ndef test_lazy():\n    print(1)\n",
    })
    found = TestHealth().detect(codebase, RuleConfig())
    assert [(v.reason, v.symbol) for v in found] == [("no_assertions", "test_lazy")]
    assert _tests_tablet(codebase).flagged_share is None


def test_the_population_is_the_source_so_tests_cannot_dilute_it(make_codebase):
    # fastapi has 15 of 47 modules untested, but 85% of its statements are
    # tests: counted in the population, they made it read 0.006. More tests of
    # a module already tested must not make an untested one weigh less.
    files = {
        "a.py": TWO_FUNCTIONS,  # 4 statements, tested
        "b.py": TWO_FUNCTIONS,  # 4 statements, untested
        "tests/test_a.py": TESTED_A.replace("pkg.a", "a"),
    }
    assert _tests_tablet(make_codebase(files)).flagged_share == pytest.approx(4 / 8)
    many = "".join(f"def test_add_{i}():\n    assert add({i}, 1) == {i + 1}\n\n" for i in range(50))
    files["tests/test_more.py"] = "from a import add\n\n" + many
    assert _tests_tablet(make_codebase(files)).flagged_share == pytest.approx(4 / 8)


def test_a_test_file_whose_tests_assert_nothing_tests_nothing(make_codebase):
    # Importing a module in a test that asserts nothing runs it, but checks
    # nothing about it.
    lazy = "from a import add\n\ndef test_add():\n    add(1, 2)\n"
    found = _untested(make_codebase, {
        "a.py": TWO_FUNCTIONS,
        "b.py": TWO_FUNCTIONS,
        "tests/test_a.py": lazy,
        "tests/test_b.py": "from b import add\n\ndef test_add():\n    assert add(1, 2) == 3\n",
    })
    assert found == ["a.py"]


def test_a_conftest_without_tests_still_speaks_for_its_imports(make_codebase):
    # Services import the application in conftest fixtures; the tests that use
    # the fixtures assert.
    assert _untested(make_codebase, {
        "app.py": TWO_FUNCTIONS,
        "other.py": TWO_FUNCTIONS,
        "tests/conftest.py": "import pytest\nfrom app import add\n\n@pytest.fixture\ndef adder():\n    return add\n",
        "tests/test_app.py": "def test_add(adder):\n    assert adder(1, 2) == 3\n",
    }) == ["other.py"]


def test_an_empty_codebase_is_not_measured(make_codebase):
    assert _detect(make_codebase, {}) is None


# --- no_assertions -------------------------------------------------------------


def test_a_test_that_asserts_nothing_is_flagged_whole(make_codebase):
    found = _detect(make_codebase, {
        "tests/test_a.py": """
            import pytest

            def test_runs():
                value = compute()
                print(value)

            class TestThing:
                @pytest.mark.slow
                def test_also_runs(self):
                    compute()

                def test_checks(self):
                    assert compute()
        """,
    })
    assert [(v.reason, v.file, v.line, v.end_line, v.symbol) for v in found] == [
        ("no_assertions", "tests/test_a.py", 3, 5, "test_runs"),
        ("no_assertions", "tests/test_a.py", 9, 10, "TestThing.test_also_runs"),
    ]


@pytest.mark.parametrize(
    "body",
    [
        "assert result",
        "self.assertEqual(result, 1)",
        "with self.assertRaises(ValueError):\n        compute()",
        "with pytest.raises(ValueError):\n        compute()",
        "with pytest.warns(UserWarning):\n        compute()",
        "mock.assert_called_once_with(result)",
        "assert_frame_equal(result, expected)",
        "check_result(result)",
        "self.check_result(result)",
        "if not result:\n        pytest.fail('no result')",
        "if not result:\n        self.fail('no result')",
    ],
)
def test_every_way_of_asserting_counts(make_codebase, body):
    test = f"import pytest\n\ndef test_it(self):\n    result = compute()\n    {body}\n"
    # A `check*` helper of the tests counts by its name, whatever it does inside.
    helpers = "def check_result(result):\n    if not result:\n        raise AssertionError(result)\n"
    assert _assertion_free(make_codebase, {"tests/test_a.py": test, "tests/helpers.py": helpers}) == []
    lazy = "def test_lazy():\n    compute()\n"
    assert _assertion_free(make_codebase, {"tests/test_a.py": test + lazy,
                                           "tests/helpers.py": helpers}) == ["test_lazy"]


def test_a_call_to_a_helper_of_the_tests_that_asserts_counts(make_codebase):
    # Measured: flask's `common_object_test(app)` and 259 of django's 615
    # assertion-free tests assert through a helper with another name.
    helpers = """
        def common_test(app):
            assert app.ok

        def run_and_verify(app):
            common_test(app)

        def run_only(app):
            app.run()
    """
    test = """
        from helpers import common_test, run_and_verify, run_only

        def test_direct(app):
            common_test(app)

        def test_through_two_helpers(app):
            run_and_verify(app)

        def test_runs(app):
            run_only(app)

        def test_source_assertion(app):
            validate(app)
    """
    source = "def validate(app):\n    assert app\n"
    assert _assertion_free(make_codebase, {"tests/helpers.py": helpers, "tests/test_a.py": test,
                                           "app.py": source}) == ["test_runs", "test_source_assertion"]


@pytest.mark.parametrize("call", ["subprocess.check_call(['true'])", "job.fail()"])
def test_a_call_named_like_an_assertion_is_not_one(make_codebase, call):
    # `subprocess.check_call` runs a command and `job.fail()` fails a job:
    # neither asserts. A `check*` helper counts when the tests define it.
    test = f"import subprocess\n\ndef test_it(job):\n    {call}\n"
    assert _assertion_free(make_codebase, {"tests/test_a.py": test}) == ["test_it"]


def test_only_test_functions_in_test_files_are_judged(make_codebase):
    files = {
        "tests/test_a.py": """
            import pytest

            @pytest.fixture
            def test_data():
                return {}

            def helper():
                return 1

            def test_outer():
                def test_inner():
                    return 2
                assert test_inner() == 2
        """,
        "app.py": "def test_connection():\n    return True\n",
    }
    assert _assertion_free(make_codebase, files) == []
    files["tests/test_a.py"] = textwrap.dedent(files["tests/test_a.py"]) + "\ndef test_lazy():\n    helper()\n"
    assert _assertion_free(make_codebase, files) == ["test_lazy"]
