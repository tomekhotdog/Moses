"""FlaggedShare charges each line once, however many Commandments flag it —
the property that stops one defect being billed four times."""

from __future__ import annotations

from moses.models import FunctionMass, Violation
from moses.tablets import TABLETS, line_share, mass_share, tablet_of

TEN_LINES = "".join(f"x{i} = {i}\n" for i in range(10))


def _v(line, end, *, commandment=11, file="a.py", suppressed=False):
    return Violation(
        commandment=commandment, reason="r", file=file,
        line=line, end_line=end, suppressed=suppressed,
    )


def test_overlapping_spans_are_charged_once(make_codebase):
    files = make_codebase({"a.py": TEN_LINES}).files
    share = line_share([_v(1, 4), _v(3, 6, commandment=12)], files)
    assert share == 0.6


def test_blank_lines_inside_a_span_are_not_counted(make_codebase):
    files = make_codebase({"a.py": "a = 1\n\n\nb = 2\nc = 3\nd = 4\n"}).files
    assert line_share([_v(1, 4)], files) == 0.5  # lines 1 and 4 of 4 non-blank


def test_suppressed_violations_do_not_flag(make_codebase):
    files = make_codebase({"a.py": TEN_LINES}).files
    assert line_share([_v(1, 5, suppressed=True)], files) == 0.0


def test_violations_outside_the_population_are_ignored(make_codebase):
    files = make_codebase({"a.py": TEN_LINES}).files
    assert line_share([_v(1, 5, file="tests/test_a.py")], files) == 0.0


def test_empty_population_is_not_measured():
    assert line_share([_v(1, 5)], []) is None
    assert mass_share([_v(1, 5)], []) is None


def test_mass_share_weights_functions_by_mass():
    masses = [FunctionMass(file="a.py", lines=(1,), mass=3.0), FunctionMass(file="a.py", lines=(20,), mass=1.0)]
    assert mass_share([_v(1, 10)], masses) == 0.75


def test_a_unit_is_flagged_through_any_of_its_members():
    # A function with a folded helper is one mass with two def lines.
    masses = [FunctionMass(file="a.py", lines=(1, 40), mass=2.0), FunctionMass(file="a.py", lines=(60,), mass=2.0)]
    assert mass_share([_v(40, 50)], masses) == 0.5


def test_every_commandment_sits_on_exactly_one_tablet():
    numbers = [n for tablet in TABLETS for n in tablet.commandments]
    assert sorted(numbers) == list(range(1, 35))
    assert tablet_of(12).name == "Complexity"
