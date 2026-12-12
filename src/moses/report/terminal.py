"""Rich-based terminal report for a Verdict."""

from __future__ import annotations

from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from ..models import Verdict
from . import strict_note, suppression_lines, tablet_note, worst_commandments, worst_violations

_GRADE_COLOR = {
    "A": "bold green",
    "B": "green",
    "C": "yellow",
    "D": "orange3",
    "E": "red",
    "F": "bold red",
}

HOTSPOT_ROWS = 10
VIOLATION_ROWS = 15


def _score_text(score: float | None) -> Text:
    if score is None:
        return Text("—", style="dim")
    style = "green" if score >= 80 else "yellow" if score >= 50 else "red"
    return Text(f"{score:.1f}", style=style)


def _percent(share: float | None) -> str:
    return "—" if share is None else f"{100 * share:.1f}%"


def _commandments_cell(tablet) -> str:
    errors = [f"#{row['number']} (error)" for row in tablet.commandments if row["status"] == "error"]
    worst = [f"#{row['number']} {row['name']} {row['score']:.0f}" for row in worst_commandments(tablet)]
    return ", ".join(worst + errors) or "nothing flagged"


def render_terminal(verdict: Verdict, console: Console | None = None) -> None:
    console = console or Console()
    color = _GRADE_COLOR.get(verdict.grade or "", "white")

    header = Text()
    if verdict.score is None:
        header.append("Score —   nothing measured", style="bold")
    else:
        header.append(f"Score {verdict.score:.1f}/100", style="bold")
        if strict_note(verdict):
            header.append(f" ({strict_note(verdict)})", style="dim")
        header.append("   ")
        header.append(f"Grade {verdict.grade}", style=color)
    ov = verdict.overview
    sub = f"{ov.get('file_count', 0)} files · {ov.get('loc', 0)} LOC · mean of the Tablets"
    console.print(Panel(header, title="MOSES", subtitle=sub, border_style=color))

    tablets = Table(title="Tablets", show_header=True, header_style="bold", expand=True)
    tablets.add_column("Tablet")
    tablets.add_column("Score", justify="right", width=7)
    tablets.add_column("Flagged", justify="right", width=8)
    tablets.add_column("Worst Commandments (score)")
    for t in verdict.tablets:
        name = t.name if t.status != "error" else f"{t.name} (error)"
        note = tablet_note(verdict, t)
        tablets.add_row(
            f"{name} ({note})" if note else name,
            _score_text(t.score),
            _percent(t.flagged_share),
            _commandments_cell(t),
        )
    console.print(tablets)

    for line in suppression_lines(verdict):
        console.print(Text(line, style="yellow"))

    if verdict.hotspots:
        hs = Table(title="Hotspots", show_header=True, header_style="bold red", expand=True)
        hs.add_column("File")
        hs.add_column("Share", justify="right", width=7)
        hs.add_column("Tablets")
        for h in verdict.hotspots[:HOTSPOT_ROWS]:
            parts = sorted(h["tablets"].items(), key=lambda item: -item[1])
            hs.add_row(
                h["file"],
                _percent(h["contribution"]),
                ", ".join(f"{name} {_percent(part)}" for name, part in parts),
            )
        console.print(hs)

    worst = worst_violations(verdict, VIOLATION_ROWS)
    if worst:
        vs = Table(
            title=f"Worst Violations ({len(worst)} of {len(verdict.violations)})",
            show_header=True,
            header_style="bold",
            expand=True,
        )
        vs.add_column("#", justify="right", width=3)
        vs.add_column("Reason")
        vs.add_column("Where")
        vs.add_column("Symbol")
        for v in worst:
            span = f"{v.line}" if v.line == v.end_line else f"{v.line}-{v.end_line}"
            vs.add_row(str(v.commandment), v.reason, f"{v.file}:{span}", v.symbol)
        console.print(vs)

    if verdict.skipped_files:
        console.print(
            Text(
                f"{len(verdict.skipped_files)} files skipped: "
                + ", ".join(f"{s['file']} ({s['reason']})" for s in verdict.skipped_files[:5]),
                style="dim",
            )
        )
