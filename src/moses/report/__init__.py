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
    """The Tablet's measured Commandments that flag something, lowest score
    first; a Commandment whose every Violation is suppressed flags nothing."""
    flagged = [
        row
        for row in tablet.commandments
        if row["status"] == "measured" and row["violation_count"] > row.get("suppressed_count", 0)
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


def strict_note(verdict: Verdict) -> str:
    """"strict N" when suppressed Violations move the Score as it is shown;
    "" otherwise."""
    if verdict.score is None or verdict.strict_score is None:
        return ""
    if f"{verdict.strict_score:.1f}" == f"{verdict.score:.1f}":
        return ""
    return f"strict {verdict.strict_score:.1f}"


def _plural(count: int, noun: str) -> str:
    return f"{count} {noun}{'' if count == 1 else 's'}"


def suppression_lines(verdict: Verdict) -> list[str]:
    """What a reader must know of the ``# moses: ignore`` comments: how many
    Violations they excuse, the ones Moses refused, and the ones that excuse
    nothing. Empty when there are none."""
    report = verdict.suppressions
    lines = []
    if report.get("count"):
        lines.append(f"{report['count']} suppressed (counted in the strict Score)")
    if report.get("errors"):
        lines.append(
            _plural(len(report["errors"]), "suppression error")
            + ": "
            + "; ".join(f"{e['file']}:{e['line']} {e['reason']}" for e in report["errors"])
        )
    if report.get("stale"):
        lines.append(
            _plural(len(report["stale"]), "stale suppression")
            + ": "
            + "; ".join(
                f"{s['file']}:{s['line']} " + ", ".join(f"C{n}" for n in s["commandments"])
                for s in report["stale"]
            )
        )
    return lines
