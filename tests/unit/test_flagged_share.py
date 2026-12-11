"""FlaggedShare charges each statement once, however many Commandments flag
it — the property that stops one defect being billed four times — and counts
statements, not lines, so that layout and comments cannot move it."""

from __future__ import annotations

import pytest

from moses.models import FunctionMass, Violation
from moses.tablets import TABLETS, mass_share, statement_share, tablet_of

TEN_LINES = "".join(f"x{i} = {i}\n" for i in range(10))


def _v(line, end, *, commandment=11, file="a.py", suppressed=False):
    return Violation(
        commandment=commandment, reason="r", file=file,
        line=line, end_line=end, suppressed=suppressed,
    )


def test_overlapping_spans_are_charged_once(make_codebase):
    files = make_codebase({"a.py": TEN_LINES}).files
    share = statement_share([_v(1, 4), _v(3, 6, commandment=12)], files)
    assert share == 0.6


def test_suppressed_violations_do_not_flag(make_codebase):
    files = make_codebase({"a.py": TEN_LINES}).files
    assert statement_share([_v(1, 5, suppressed=True)], files) == 0.0


def test_violations_outside_the_population_are_ignored(make_codebase):
    files = make_codebase({"a.py": TEN_LINES}).files
    assert statement_share([_v(1, 5, file="tests/test_a.py")], files) == 0.0


COMPACT = """
def f(a, b):
    if a and b:
        return [a, b]
    return []

def g():
    return 1
"""

# The same program: wrapped, spaced out, commented and given docstrings.
SPREAD_OUT = '''
def f(a,
      b):
    """Pair them up.

    Or do not.
    """
    # why

    if (a and
            b):
        return [
            a,
            b,
        ]

    return []  # nothing


def g():
    """One."""
    return 1
'''


@pytest.mark.parametrize("source, span", [(COMPACT, (1, 4)), (SPREAD_OUT, (1, 16))])
def test_layout_comments_and_docstrings_do_not_move_the_share(make_codebase, source, span):
    # f is four statements (def, if, return, return) of six.
    files = make_codebase({"a.py": source}).files
    assert statement_share([_v(*span)], files) == pytest.approx(4 / 6)


def test_a_span_flags_every_statement_it_touches(make_codebase):
    files = make_codebase({
        "a.py": """
            def f(d):
                x = 1
                return (
                    d.get("a", {})
                    .get("b")
                )
        """,
    }).files
    # Lines 4-5 lie inside the return statement, which starts on line 3.
    assert statement_share([_v(4, 5)], files) == pytest.approx(1 / 3)
    # The header of a compound statement is its own statement.
    assert statement_share([_v(1, 1)], files) == pytest.approx(1 / 3)


def test_a_flagged_comment_weighs_what_a_statement_does(make_codebase):
    files = make_codebase({
        "a.py": """
            x = 1
            # y = 2
            # z = 3
            w = 4
            # a note that earns its place
        """,
    }).files
    assert statement_share([], files) == 0.0
    # Two flagged comment lines join two statements: 2 of 4.
    assert statement_share([_v(2, 3)], files) == 0.5
    # A Span that touches a statement charges the statement, not its comments.
    assert statement_share([_v(1, 3)], files) == 0.5


def test_nothing_to_count_is_not_measured(make_codebase):
    files = make_codebase({"a.py": "# only a comment\n", "b.py": "def broken(:\n"}).files
    assert statement_share([_v(1, 1)], []) is None
    assert statement_share([], files) is None
    # A flagged comment is something to count, even in a file with no statement.
    assert statement_share([_v(1, 1)], files) == 1.0


def test_a_comment_inside_flagged_code_is_charged_once_not_twice(make_codebase):
    files = make_codebase({
        "a.py": """
            def f():
                x = 1
                # y = 2
                return x

            z = 3
        """,
    }).files
    function = [_v(1, 4)]
    assert statement_share(function, files) == pytest.approx(3 / 4)
    # The union of two Spans cannot weigh more than the larger one.
    assert statement_share(function + [_v(3, 3, commandment=17)], files) == pytest.approx(3 / 4)
    assert statement_share([_v(3, 3, commandment=17)], files) == pytest.approx(1 / 5)


def test_lines_that_belong_to_no_statement_flag_nothing(make_codebase):
    # except:, else: and decorator lines are not statements. Every detector
    # spans the handler, the function or the def line; one that flagged such
    # a line alone would weigh nothing.
    files = make_codebase({
        "a.py": """
            @decorated
            def f():
                try:
                    a = 1
                except E:
                    b = 2
                else:
                    c = 3
        """,
    }).files
    for line in (1, 5, 7):
        assert statement_share([_v(line, line)], files) == 0.0
    assert statement_share([_v(5, 6)], files) == pytest.approx(1 / 5)


def test_statements_sharing_a_line_are_each_counted(make_codebase):
    files = make_codebase({"a.py": "a = 1; b = 2\nif a: c = 3\nd = 4\n"}).files
    assert statement_share([_v(1, 1)], files) == pytest.approx(2 / 5)
    assert statement_share([_v(2, 2)], files) == pytest.approx(2 / 5)


def test_a_span_naming_a_statement_flags_that_statement_alone(make_codebase):
    # A smell found in one statement of a shared line must weigh what it
    # weighs once a formatter has put every statement on its own line.
    files = make_codebase({"a.py": "a = 1; b = 2\nif a: c = 3\nd = 4\n"}).files
    named = [Violation(commandment=25, reason="r", file="a.py", line=2, end_line=2, column=6)]
    assert statement_share(named, files) == pytest.approx(1 / 5)
    header = [Violation(commandment=25, reason="r", file="a.py", line=2, end_line=2, column=0)]
    assert statement_share(header, files) == pytest.approx(1 / 5)
    both = named + header + [Violation(commandment=25, reason="r", file="a.py", line=1, end_line=1, column=7)]
    assert statement_share(both, files) == pytest.approx(3 / 5)
    # a column where no statement begins names nothing: the line is flagged
    stray = [Violation(commandment=25, reason="r", file="a.py", line=2, end_line=2, column=3)]
    assert statement_share(stray, files) == pytest.approx(2 / 5)


def test_a_named_statement_weighs_the_same_on_one_line_or_two(make_codebase):
    one = make_codebase({"a.py": "if a: c = 3\n"}).files
    two = make_codebase({"b.py": "if a:\n    c = 3\n"}).files
    in_one = [Violation(commandment=25, reason="r", file="a.py", line=1, end_line=1, column=0)]
    in_two = [Violation(commandment=25, reason="r", file="b.py", line=1, end_line=1, column=0)]
    assert statement_share(in_one, one) == statement_share(in_two, two) == 0.5


def test_many_comment_spans_are_counted_in_linear_time(make_codebase):
    import time

    count = 20_000
    files = make_codebase({"a.py": "".join(f"# c{i}\n" for i in range(count)) + "x = 1\n"}).files
    spans = [_v(line, line, commandment=34) for line in range(1, count + 1)]
    start = time.perf_counter()
    assert statement_share(spans, files) == pytest.approx(count / (count + 1))
    assert time.perf_counter() - start < 3.0


def test_empty_population_is_not_measured():
    assert mass_share([_v(1, 5)], []) is None


def test_mass_share_weights_functions_by_mass():
    masses = [FunctionMass(file="a.py", lines=(1,), mass=3.0), FunctionMass(file="a.py", lines=(20,), mass=1.0)]
    assert mass_share([_v(1, 10)], masses) == 0.75


def test_a_function_is_flagged_through_any_of_its_members():
    # A function with a folded helper is one mass with two def lines.
    masses = [FunctionMass(file="a.py", lines=(1, 40), mass=2.0), FunctionMass(file="a.py", lines=(60,), mass=2.0)]
    assert mass_share([_v(40, 50)], masses) == 0.5


def test_a_function_flagged_twice_is_charged_once():
    masses = [FunctionMass(file="a.py", lines=(1, 40), mass=3.0), FunctionMass(file="a.py", lines=(60,), mass=1.0)]
    twice = [_v(1, 50), _v(1, 50, commandment=12), _v(40, 45, commandment=14)]
    assert mass_share(twice, masses) == 0.75


def test_a_span_flags_only_functions_of_its_own_file():
    masses = [FunctionMass(file="a.py", lines=(1,), mass=1.0), FunctionMass(file="b.py", lines=(1,), mass=1.0)]
    assert mass_share([_v(1, 10, file="b.py")], masses) == 0.5


def test_a_span_includes_its_last_line():
    masses = [FunctionMass(file="a.py", lines=(10,), mass=1.0), FunctionMass(file="a.py", lines=(11,), mass=1.0)]
    assert mass_share([_v(1, 10)], masses) == 0.5


def test_a_span_that_ends_before_it_starts_is_a_detector_bug():
    with pytest.raises(ValueError, match="Span"):
        _v(10, 9)
    with pytest.raises(ValueError, match="Span"):
        _v(0, 3)


def test_every_commandment_sits_on_exactly_one_tablet():
    numbers = [n for tablet in TABLETS for n in tablet.commandments]
    assert sorted(numbers) == list(range(1, 35))
    assert tablet_of(12).name == "Complexity"
    assert [tablet.name for tablet in TABLETS if tablet.by_mass] == ["Complexity"]
