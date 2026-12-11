"""#34 flags comments that cost a line and say nothing the code does not:
the reader learns to skip comments, and then skips the one that mattered."""

from __future__ import annotations

import pytest

from moses.commandments.c34_comments import CommentsEarnTheirPlace
from moses.engine import run


def _found(make_codebase, source):
    codebase = make_codebase({"a.py": source})
    found = CommentsEarnTheirPlace().detect(codebase, CommentsEarnTheirPlace.RuleConfig())
    return found if found is None else [(v.reason, v.line) for v in found]


@pytest.mark.parametrize(
    "comment, statement",
    [
        ("# increment the counter", "counter += 1"),
        ("# Create the user", "user = User(name)"),
        ("# Loop over items", "for item in items:\n    pass"),
        ("# Check if user is admin", "if user.is_admin:\n    pass"),
        ("# Return response", "return response"),
        ("# Set the max retries.", "self.maxRetries = 3"),
    ],
)
def test_a_comment_that_only_names_what_the_statement_names_is_flagged(
    make_codebase, comment, statement
):
    body = f"{comment}\n{statement}".replace("\n", "\n    ")
    source = f"def f(self, items, user, name, response, counter):\n    {body}\n"
    assert _found(make_codebase, source) == [("restates_code", 2)]


@pytest.mark.parametrize(
    "comment, statement",
    [
        # a reason brings a word the code does not have
        ("# Retry because the API is flaky", "retry(call)"),
        ("# counter is shared with the worker thread", "counter += 1"),
        # narration words alone restate nothing in particular
        ("# Initialize", "counter = 0"),
        # the words belong to the body, not to the statement the comment is above
        ("# total", "for item in items:\n    total = item"),
        # a label for what follows names things and narrates nothing
        ("# Counters", "counter = 0"),
        ("# server errors", "SERVER_ERROR = 500"),
        # a prohibition is not a description
        ("# Do not use the counter", "counter = 0"),
        # words inside a string are data, not names
        ("# Set random bit", "common = bits[-1] != 'random'"),
    ],
)
def test_a_comment_that_adds_something_is_not_flagged(make_codebase, comment, statement):
    body = f"{comment}\n{statement}".replace("\n", "\n    ")
    source = f"def f(items, counter, call):\n    {body}\n"
    assert _found(make_codebase, source) == []


def test_a_block_comment_and_a_comment_not_above_code_are_left_alone(make_codebase):
    source = """
        def f(counter):
            # the counter
            # counts
            counter += 1

            # counter

            return counter  # counter
    """
    assert _found(make_codebase, source) == []


def test_banners_debris_and_bare_suppressions_are_flagged(make_codebase):
    source = """
        import os  # noqa
        import sys  # noqa: F401, E402
        import re  # noqa: F401 - re-exported for plugins

        # ---------------- helpers ----------------
        x = compute()  # type: ignore[no-untyped-call]
        y = compute()  # type: ignore[no-untyped-call]  # the stub is wrong upstream
        # TODO: remove after the migration
        z = 1  # FIXME
        todo_list = []  # the TODOS table is loaded lazily
    """
    assert _found(make_codebase, source) == [
        ("unexplained_suppression", 1),
        ("unexplained_suppression", 2),
        ("banner", 5),
        ("unexplained_suppression", 6),
        ("todo_debris", 8),
        ("todo_debris", 9),
    ]


@pytest.mark.parametrize(
    "comment",
    ["# ####################", "# ===== Helpers =====", "#----------", "# ORDERING METHODS ####"],
)
def test_a_rule_of_punctuation_at_either_end_is_a_banner(make_codebase, comment):
    assert _found(make_codebase, f"{comment}\nX = 1\n") == [("banner", 1)]


@pytest.mark.parametrize(
    "comment",
    ["# +----+----+", "# see https://example.com/a____b for why", "# -*- coding: utf-8 -*-", "# a --- b"],
)
def test_tables_links_and_cookies_are_not_banners(make_codebase, comment):
    assert _found(make_codebase, f"{comment}\nX = 1\n") == []


@pytest.mark.parametrize(
    "comment, flagged",
    [
        ("# NOQA", True),
        ("# noqa:e501", True),
        ("# noqa : F401", True),
        ("# noqa: F401 (re-exported)", False),
        ("# pragma: no cover", False),
        ("# pyright: ignore", False),
    ],
)
def test_suppressions_are_matched_as_the_checkers_read_them(make_codebase, comment, flagged):
    expected = [("unexplained_suppression", 1)] if flagged else []
    assert _found(make_codebase, f"import os  {comment}\n") == expected


def test_a_comment_above_a_decorated_function_is_read_against_its_signature(make_codebase):
    source = """
        # Define the handler
        @route("/")
        def handler(request):
            return request
    """
    assert _found(make_codebase, source) == [("restates_code", 1)]


def test_a_comment_closing_a_function_is_named_after_that_function(make_codebase):
    # Its Fingerprint must not be numbered among the module's own comments.
    source = """
        class A:
            def f(self):
                x = 1
                # TODO later

            # TODO more methods

        # TODO module
        def g():
            pass
    """
    codebase = make_codebase({"a.py": source})
    found = CommentsEarnTheirPlace().detect(codebase, CommentsEarnTheirPlace.RuleConfig())
    assert [(v.line, v.symbol) for v in found] == [(4, "A.f"), (6, "A"), (8, "")]


def test_a_hash_in_a_string_is_not_a_comment(make_codebase):
    assert _found(make_codebase, 'X = "# TODO ----"\n') == []


def test_no_parsable_file_is_not_measured(make_codebase):
    assert _found(make_codebase, "def broken(:\n") is None


def test_a_flagged_comment_is_charged_and_a_good_one_is_free(tmp_path):
    source = '"""Doc."""\nX = 1\n# TODO: tidy\nY = 2\n# Y is read by the scheduler\nZ = 3\n'
    (tmp_path / "a.py").write_text(source, encoding="utf-8")
    (tablet,) = [t for t in run(tmp_path).tablets if t.name == "Hygiene"]
    assert tablet.flagged_share == pytest.approx(1 / 4)  # one comment, with three statements
