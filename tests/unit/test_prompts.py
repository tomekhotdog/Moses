"""The brief's "In this Codebase" section: what an agent is told to fix."""

from __future__ import annotations

from moses.models import TabletResult, Verdict, Violation
from moses.prompts import brief_for, prompt_for


def test_the_count_above_the_listing_is_of_the_violations_it_lists():
    # A suppressed Violation is not listed and not to be fixed; counting it
    # in the header tells the agent there is more to do than it is shown.
    row = {"number": 25, "name": "No magic numbers", "status": "measured",
           "flagged_share": 0.1, "score": 50.0, "violation_count": 3}
    verdict = Verdict(
        score=50.0,
        grade="C",
        tablets=[TabletResult("Clarity", "measured", 0.1, 50.0, commandments=[row])],
        violations=[
            Violation(25, "magic_number", "a.py", 1, 1),
            Violation(25, "magic_number", "a.py", 2, 2),
            Violation(25, "magic_number", "a.py", 3, 3, suppressed=True),
        ],
    )
    section = prompt_for(25, verdict).split("## In this Codebase", 1)[1]
    assert "2 Violations (1 suppressed)" in section
    assert section.count("- a.py:") == 2


STRING_FIELDS = ("name", "summary", "target_shape", "violation_shape", "interactions")


def test_every_brief_field_is_text_an_agent_can_read():
    # The brief is prose rendered line by line into an agent's prompt; a
    # field that parsed as a table (a stray `:` in the YAML it came from made
    # #18's anti-pattern one) is printed as a Python dict, not advice.
    from moses.commandments import ALL_COMMANDMENTS

    for number in sorted(c.number for c in ALL_COMMANDMENTS):
        brief = brief_for(number)
        for field in STRING_FIELDS:
            assert isinstance(brief.get(field, ""), str), (number, field)
        anti_patterns = brief.get("anti_patterns", [])
        assert isinstance(anti_patterns, list), number
        assert all(isinstance(item, str) for item in anti_patterns), (number, anti_patterns)
        assert set(brief) <= {*STRING_FIELDS, "anti_patterns"}, (number, sorted(brief))
