"""#9 flags a name that tells the reader nothing where the reader needs to be
told: a one-letter local carried across a stretch of code, a two-letter public
name. #10 flags a public function that spells an operation differently from
the rest of the Codebase, so that a reader wonders whether the difference
means something. Both span the line that binds the name."""

from __future__ import annotations

from moses.commandments.c09_meaningful_names import MeaningfulNames
from moses.commandments.c10_one_name_per_concept import OneNamePerConcept


def _run(rule_class, make_codebase, files, **config):
    if isinstance(files, str):
        files = {"a.py": files}
    rule = rule_class()
    found = rule.detect(make_codebase(files), rule.RuleConfig(**config))
    return found if found is None else [(v.reason, v.symbol, v.line, v.end_line, v.detail) for v in found]


def _body(statements: int) -> str:
    return "".join(f"    step{i} = {i}\n" for i in range(statements))


# --- #9 -------------------------------------------------------------------


# The live-range fixtures are sized to a Budget of 10 statements, so that
# they test how the range is counted, whatever default the Benchmark sets.
RANGE = {"live_range_budget": 10}


def test_a_one_letter_local_carried_past_the_budget_is_flagged_where_it_is_bound(make_codebase):
    source = "def mean(values):\n    t = sum(values)\n" + _body(10) + "    return t / len(values)\n"
    assert _run(MeaningfulNames, make_codebase, source, **RANGE) == [
        ("cryptic_name", "mean", 2, 2, {"name": "t", "live_range": 11})
    ]


def test_a_one_letter_local_used_within_the_budget_is_not(make_codebase):
    source = "def mean(values):\n    t = sum(values)\n" + _body(9) + "    return t / len(values)\n"
    assert _run(MeaningfulNames, make_codebase, source, **RANGE) == []


def test_the_live_range_is_counted_in_statements_not_lines(make_codebase):
    # The same eleven statements, spread over many more lines: a reformat
    # must not turn a name cryptic.
    wrapped = "".join(f"    step{i} = (\n        {i}\n    )\n" for i in range(9))
    source = "def mean(values):\n    t = sum(values)\n" + wrapped + "    return t / len(values)\n"
    assert _run(MeaningfulNames, make_codebase, source, **RANGE) == []


def test_a_comprehension_target_lives_in_its_own_scope(make_codebase):
    source = (
        "def scale(rows):\n    first = [a * 2 for a in rows]\n" + _body(12)
        + "    return first + [a * 3 for a in rows]\n"
    )
    assert _run(MeaningfulNames, make_codebase, source) == []
    # guard: a comprehension reading a one-letter local of the function uses it
    late = "def scale(rows):\n    t = len(rows)\n" + _body(12) + "    return [a / t for a in rows]\n"
    assert [(r, d["name"]) for r, _s, _l, _e, d in _run(MeaningfulNames, make_codebase, late)] == [
        ("cryptic_name", "t")
    ]


def test_a_nested_function_has_its_own_locals(make_codebase):
    # The x of the inner function is not the x of the outer one.
    source = (
        "def outer(values):\n    x = 1\n" + _body(12)
        + "    def inner():\n        x = 2\n        return x\n    return inner() + len(values)\n"
    )
    assert _run(MeaningfulNames, make_codebase, source) == []
    # guard: an x the closure reads from outside is the outer x, used late
    closure = source.replace("        x = 2\n", "")
    assert [(r, s, d["name"]) for r, s, _l, _e, d in _run(MeaningfulNames, make_codebase, closure)] == [
        ("cryptic_name", "outer", "x")
    ]


def test_underscore_is_a_deliberate_throwaway(make_codebase):
    source = "def mean(values):\n    _ = sum(values)\n" + _body(12) + "    return _\n"
    assert _run(MeaningfulNames, make_codebase, source) == []


def test_a_short_public_name_is_flagged_on_its_def_statement(make_codebase):
    source = """
        class Ok:
            pass

        def go(
            x,
        ):
            return x

        def _go(x):
            return x
    """
    assert _run(MeaningfulNames, make_codebase, source) == [
        ("short_public_name", "Ok", 1, 1, {"name": "Ok"}),
        ("short_public_name", "go", 4, 6, {"name": "go"}),
    ]


def test_a_module_with_nothing_nameable_is_not_measured(make_codebase):
    assert _run(MeaningfulNames, make_codebase, "VALUE = 1\n") is None
    assert _run(MeaningfulNames, make_codebase, "def value():\n    return 1\n") == []


# --- #10 ------------------------------------------------------------------


def test_the_verb_most_functions_use_is_the_convention(make_codebase):
    source = """
        def get_user(user_id):
            return user_id

        def get_account(account_id):
            return account_id

        def fetch_order(
            order_id,
        ):
            return order_id
    """
    assert _run(OneNamePerConcept, make_codebase, source) == [
        ("mixed_synonyms", "fetch_order", 7, 9, {"verb": "fetch", "convention": "get"})
    ]


def test_on_a_tie_the_alphabetically_first_verb_is_the_convention(make_codebase):
    source = """
        def fetch_user(user_id):
            return user_id

        class Accounts:
            def get_account(self, account_id):
                return account_id
    """
    assert _run(OneNamePerConcept, make_codebase, source) == [
        ("mixed_synonyms", "Accounts.get_account", 5, 5, {"verb": "get", "convention": "fetch"})
    ]


def test_every_mixed_cluster_is_judged_on_its_own(make_codebase):
    source = """
        def get_user(user_id):
            return user_id

        def make_user(name):
            return name

        def build_account(name):
            return name

        def build_order(name):
            return name
    """
    assert [(s, d) for _r, s, _l, _e, d in _run(OneNamePerConcept, make_codebase, source)] == [
        ("make_user", {"verb": "make", "convention": "build"})
    ]


def test_private_dunder_and_nested_functions_are_not_the_vocabulary(make_codebase):
    source = """
        def get_user(user_id):
            def fetch_row(row_id):
                return row_id
            return fetch_row(user_id)

        def _fetch_account(account_id):
            return account_id
    """
    assert _run(OneNamePerConcept, make_codebase, source) == []
    # guard: the same verb on a public function of its own is the vocabulary
    public = source + "\n        def fetch_order(order_id):\n            return order_id\n"
    assert [(s, d) for _r, s, _l, _e, d in _run(OneNamePerConcept, make_codebase, public)] == [
        ("get_user", {"verb": "get", "convention": "fetch"})
    ]


def test_a_codebase_without_a_verb_of_any_cluster_is_not_measured(make_codebase):
    assert _run(OneNamePerConcept, make_codebase, "def zorble():\n    pass\n") is None
    assert _run(OneNamePerConcept, make_codebase, "def get_zorble():\n    pass\n") == []
