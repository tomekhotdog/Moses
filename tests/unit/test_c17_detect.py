"""#17 flags code left behind in comments: it is never run, never updated,
and every reader has to decide whether it still matters."""

from __future__ import annotations

from moses.commandments.c17_commented_out_code import NoCommentedOutCode
from moses.models import Comment


def _found(make_codebase, source):
    codebase = make_codebase({"a.py": source})
    return NoCommentedOutCode().detect(codebase, NoCommentedOutCode.RuleConfig())


def test_comments_are_read_as_tokens_not_as_lines(make_codebase):
    (source,) = make_codebase({
        "a.py": '''
            X = "# not a comment"  # trailing
            # own line
            Y = """
            # inside a string
            """
        ''',
    }).files
    assert source.comments == (
        Comment(line=1, column=23, text="# trailing", own_line=False),
        Comment(line=2, column=0, text="# own line", own_line=True),
    )


def test_a_file_that_cannot_be_tokenised_has_no_comments(make_codebase):
    (source,) = make_codebase({"a.py": "# note\nx = (\n"}).files
    assert source.comments == ()


def test_commented_out_code_is_flagged_with_the_lines_it_covers(make_codebase):
    source = """
        def total(xs):
            # Old version, kept for reference:
            # result = 0
            # for x in xs:
            #     result += x
            return sum(xs)
    """
    (violation,) = _found(make_codebase, source)
    assert (violation.reason, violation.symbol) == ("commented_out_code", "total")
    assert (violation.line, violation.end_line) == (3, 5)


def test_prose_and_code_shown_in_strings_are_not_flagged(make_codebase):
    source = '''
        # This module loads the configuration from disk and
        # validates every section before it is used.
        USAGE = """
        # x = load(path)
        # y = validate(x)
        """

        def f():
            x = 1  # x = 2
            y = 2  # y = 3
            return x + y
    '''
    assert _found(make_codebase, source) == []


def test_examples_and_notes_that_happen_to_parse_are_not_flagged(make_codebase):
    source = """
        # {userinfo}@    (optional)
        # {host}
        X = 1
        # "2005-07-29 15:48:00.590358-05"
        # "2005-07-29 09:56:00-05"
        Y = 2
        # note: this
        # todo: that
    """
    assert _found(make_codebase, source) == []


def test_two_blocks_are_two_violations(make_codebase):
    source = """
        # a = 1
        # b = 2
        X = 1
        # c = f(a)
        # d = g(b)
    """
    found = _found(make_codebase, source)
    assert [(v.line, v.end_line, v.symbol) for v in found] == [(1, 2, ""), (4, 5, "")]


def test_no_parsable_file_is_not_measured(make_codebase):
    assert _found(make_codebase, "def broken(:\n") is None


def test_commented_out_code_that_was_indented_is_still_code(make_codebase):
    source = """
        def f():
            pass
        #     x = compute(1)
        #     y = other(x)

        class K:
            def m(self):
                return 1
                #     if self.ready:
                #         self.go()
    """
    assert [(v.line, v.end_line) for v in _found(make_codebase, source)] == [(3, 4), (9, 10)]


def test_a_long_block_of_prose_is_read_in_bounded_time(make_codebase):
    import time

    prose = "".join(f"# Sentence {i}: it ends with a full stop.\n" for i in range(400))
    start = time.perf_counter()
    assert _found(make_codebase, prose + "X = 1\n") == []
    assert time.perf_counter() - start < 2.0
