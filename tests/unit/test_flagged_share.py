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


def test_a_file_without_statements_is_not_measured(make_codebase):
    files = make_codebase({"a.py": "# only a comment\n", "b.py": "def broken(:\n"}).files
    assert statement_share([_v(1, 1)], []) is None
    assert statement_share([], files) is None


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
