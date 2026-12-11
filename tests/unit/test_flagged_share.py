"""FlaggedShare charges each line once, however many Commandments flag it —
the property that stops one defect being billed four times."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from moses.models import FunctionMass, SourceFile, Violation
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


def test_line_numbers_agree_with_the_parser():
    # A form feed (an Emacs page break) is whitespace to Python, not a newline.
    # Spans come from `ast`, so the population must count lines the same way.
    text = "import os\n\x0c\ndef f():\n    return 1\n\x0c\ndef g():\n    return 2\n"
    g = ast.parse(text).body[2]
    source = SourceFile(path=Path("a.py"), relpath="a.py", text=text)
    assert line_share([_v(g.lineno, g.end_lineno)], [source]) == 0.4


def test_a_span_running_past_the_file_costs_nothing_extra(make_codebase):
    files = make_codebase({"a.py": TEN_LINES}).files
    assert line_share([_v(5, 10**9)], files) == 0.6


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
