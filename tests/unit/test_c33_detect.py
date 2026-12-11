"""#33 flags code that cannot run or that nothing uses. It still has to be
read, kept compiling and carried through every refactoring."""

from __future__ import annotations

from moses.commandments.c33_dead_code import DeadCode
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
