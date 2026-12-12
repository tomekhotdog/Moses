"""The brief's "In this Codebase" section: what an agent is told to fix."""

from __future__ import annotations

from moses.models import TabletResult, Verdict, Violation
from moses.prompts import prompt_for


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
