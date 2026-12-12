"""Report renderers for Moses Verdicts, and what they share: which
Commandments and Violations a reader should see first."""

from __future__ import annotations

from ..models import TabletResult, Verdict, Violation


NO_TEST_FILE = "no test file found"


def tablet_note(verdict: Verdict, tablet: TabletResult) -> str:
    """What a reader must know next to a Tablet's score: a Tests Tablet
    judged without a single test file most likely means the tests lie
    outside the judged path, undeclared (``[tool.moses] tests``)."""
    if tablet.name == "Tests" and verdict.overview.get("test_file_count") == 0:
        return NO_TEST_FILE
    return ""


def worst_commandments(tablet: TabletResult, limit: int = 3) -> list[dict]:
    """The Tablet's measured Commandments that flag something, lowest score first."""
    flagged = [
        row for row in tablet.commandments if row["status"] == "measured" and row["violation_count"]
    ]
    return sorted(flagged, key=lambda row: (row["score"], row["number"]))[:limit]


def worst_violations(verdict: Verdict, limit: int, per_commandment: int = 3) -> list[Violation]:
    """Unsuppressed Violations of the lowest-scoring Commandments first, and
    within a Commandment the widest Span first; at most ``per_commandment``
    of each until every Commandment has had its turn, so one noisy rule does
    not fill the list. All are in the Verdict; only rendering truncates."""
    scores = {row["number"]: row["score"] for row in verdict.commandments if row["score"] is not None}
    live = [v for v in verdict.violations if not v.suppressed]
    live.sort(
        key=lambda v: (scores.get(v.commandment, 100.0), v.commandment, v.line - v.end_line, v.file, v.line)
    )
    taken: dict[int, int] = {}
    first, rest = [], []
    for v in live:
        taken[v.commandment] = taken.get(v.commandment, 0) + 1
        (first if taken[v.commandment] <= per_commandment else rest).append(v)
    return (first + rest)[:limit]
