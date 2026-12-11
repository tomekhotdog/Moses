"""#15 flags a function that both answers a question and changes the world:
a caller who only wanted the answer changes state it never meant to, and a
caller who wanted the change gets a value it has to know to ignore."""

from __future__ import annotations

import pytest

from moses.commandments.c15_command_query import CommandQuery


def _run(make_codebase, source):
    rule = CommandQuery()
    found = rule.detect(make_codebase({"a.py": source}), rule.RuleConfig())
    return found if found is None else [(v.reason, v.symbol, v.line, v.end_line) for v in found]


@pytest.mark.parametrize(
    "change",
    [
        "self.count += 1",
        "self.items[key] = value",
        "key.owner = self",
        "self.seen.last = key",
    ],
)
def test_returning_a_value_and_changing_state_is_flagged_over_the_function(make_codebase, change):
    source = f"""
        class Store:
            def take(self, key, value):
                {change}
                return value
    """
    assert _run(make_codebase, source) == [("mixed_command_query", "Store.take", 2, 4)]


def test_a_global_or_nonlocal_rebound_is_state_that_outlives_the_call(make_codebase):
    source = """
        COUNT = 0

        def bump():
            global COUNT
            COUNT += 1
            return COUNT

        def counter():
            total = 0
            def add(n):
                nonlocal total
                total += n
                return total
            return add
    """
    assert [symbol for _r, symbol, *_ in _run(make_codebase, source)] == ["bump", "counter.add"]


def test_a_command_or_a_query_alone_is_not_flagged(make_codebase):
    source = """
        class Store:
            def put(self, key, value):
                self.items[key] = value

            def get(self, key):
                return self.items[key]

            def clear(self):
                self.items = {}
                return None
    """
    assert _run(make_codebase, source) == []


def test_filling_in_an_object_the_function_made_changes_nothing_outside(make_codebase):
    # The dict and the response are the function's own until it returns them.
    source = """
        def summary(rows):
            totals = {}
            for row in rows:
                totals[row.key] = row.value
            response = Response()
            response.status = 200
            return totals, response
    """
    assert _run(make_codebase, source) == []
    # guard: an alias of the caller's object is not the function's own
    aliased = source.replace("totals = {}", "totals = rows.index")
    assert [symbol for _r, symbol, *_ in _run(make_codebase, aliased)] == ["summary"]


def test_a_loop_variable_is_the_caller_s_object(make_codebase):
    source = """
        def mark(rows):
            for row in rows:
                row.seen = True
            return len(rows)
    """
    assert [symbol for _r, symbol, *_ in _run(make_codebase, source)] == ["mark"]


def test_returning_self_is_a_fluent_command_not_a_query(make_codebase):
    source = """
        class Query:
            def where(self, clause):
                self.clauses.append(clause)
                self.dirty = True
                return self
    """
    assert _run(make_codebase, source) == []
    # guard: returning something else from the same command is a query too
    assert len(_run(make_codebase, source.replace("return self", "return self.clauses"))) == 1


def test_the_keyword_arguments_dict_is_made_for_the_call(make_codebase):
    # Python builds a new dict for **kwargs on every call; filling it in
    # changes nothing the caller can see.
    source = """
        def request(method, **kwargs):
            kwargs["timeout"] = 5
            return send(method, **kwargs)
    """
    assert _run(make_codebase, source) == []
    # guard: a dict handed in as a plain parameter is the caller's
    plain = source.replace("**kwargs):", "kwargs):").replace("**kwargs)\n", "kwargs)\n")
    assert [symbol for _r, symbol, *_ in _run(make_codebase, plain)] == ["request"]


def test_returning_the_object_it_changed_hands_it_back_not_an_answer(make_codebase):
    # A decorator that marks its function, an auth hook that signs the
    # request it was handed: the shape of `return self`, on an argument.
    source = """
        def sync_only(func):
            func.sync_capable = True
            return func

        class TokenAuth:
            def __call__(self, request):
                request.headers["Authorization"] = self.token
                return request
    """
    assert _run(make_codebase, source) == []
    # guard: an answer beside the hand-back is still an answer
    answering = source.replace("            return func\n", "            if func.ready:\n                return func.name\n            return func\n")
    assert [symbol for _r, symbol, *_ in _run(make_codebase, answering)] == ["sync_only"]


def test_a_nested_function_answers_for_itself(make_codebase):
    source = """
        class Store:
            def make_reader(self):
                self.readers += 1
                def read(key):
                    return key
                read.store = None
    """
    # make_reader returns nothing; read changes nothing
    assert _run(make_codebase, source) == []


def test_a_codebase_without_a_function_is_not_measured(make_codebase):
    assert _run(make_codebase, "X = 1\n") is None
    assert _run(make_codebase, "def f():\n    return 1\n") == []
