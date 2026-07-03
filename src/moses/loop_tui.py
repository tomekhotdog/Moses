"""Textual dashboard for a live Moses loop campaign.

`MosesLoopApp` polls `loop_watch.read_state` on a timer and renders the campaign:
header stats, score sparkline, an iterations table, the weakest-commandment
breakdown, the latest diff, and a live log tail. On completion it shows a summary
screen. Strictly read-only over the ledger; the supervised subprocess (if any) is
terminated by the caller.

Render logic is split into pure module functions (`stats_text`, `breakdown_text`,
`bar`) so it is unit-testable without an event loop.
"""

from __future__ import annotations

import time
from pathlib import Path

from rich.markup import escape
from rich.text import Text
from textual.app import App, ComposeResult
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import Screen
from textual.widgets import DataTable, Footer, Header, Log, Static

from .loop_watch import CampaignState, CurrentIteration, read_log, read_state
from .models import grade_for

_SPINNER = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"

# A vivid pastel palette — saturated but still soft, legible on dark terminals.
_MINT = "#5ee8bf"
_PERIWINKLE = "#89b4ff"
_LAVENDER = "#c8a2ff"
_PEACH = "#ffc078"
_ROSE = "#ff8fa3"
_GREEN = "#7fe882"
_MUTED = "#9a9ab2"


def _delta_colour(d: float) -> str:
    return _GREEN if d > 0 else (_ROSE if d < 0 else _MUTED)


def bar(score: float, width: int = 20) -> str:
    filled = int(round(max(0.0, min(100.0, score)) / 100 * width))
    return "█" * filled + "·" * (width - filled)


def current_text(current: CurrentIteration | None, target: str, elapsed_s: float, frame: int) -> str:
    """The in-flight iteration line: spinner, phase, elapsed, target, before-score."""
    if current is None:
        return "idle between iterations…"
    spin = _SPINNER[frame % len(_SPINNER)]
    mm, ss = divmod(max(0, int(elapsed_s)), 60)
    before = "—" if current.before_score is None else current.before_score
    return (
        f"[b]Iteration {current.iteration}/{current.max_iterations}[/b]  "
        f"[{_PEACH}]{spin} {current.phase}[/]   {mm:02d}:{ss:02d}\n"
        f"target: [{_LAVENDER}]{target or '—'}[/]    before: {before}"
    )


def stats_text(s: CampaignState, max_iterations: int) -> str:
    if not s.exists:
        return "waiting for campaign…"
    done = len(s.rows)
    gain = s.total_gain
    sign = "+" if gain >= 0 else ""
    final = s.final_score
    gain_col = _GREEN if gain >= 0 else _ROSE
    return (
        f"baseline {s.baseline_score} {s.baseline_grade or ''}    "
        f"best [{_MINT}]{s.best_score} {s.best_grade or ''}[/]    "
        f"iter {done}/{max_iterations}\n"
        f"Score [{_PERIWINKLE}]{s.sparkline}[/]  {s.baseline_score}→{final} "
        f"([{gain_col}]{sign}{gain}[/])"
    )


def breakdown_text(s: CampaignState) -> str:
    """Every measured rule with its score, Δ-vs-baseline, and a ◀ on the target
    (the current weakest rule the loop is most likely to attack next)."""
    if not s.all_rules:
        return "no verdict yet…"
    target_n = s.all_rules[0].number
    lines = ["[b]Commandments  (score · Δ base)[/b]", ""]
    for r in s.all_rules:
        base = s.baseline_rules.get(r.number)
        if base is None:
            delta = "   - "
        else:
            d = r.score - base
            delta = f"[{_delta_colour(d)}]{d:+5.1f}[/]"
        marker = f" [{_ROSE}]◀[/]" if r.number == target_n else ""
        lines.append(f"C{r.number:<2} {bar(r.score, 10)} {r.score:5.1f} {delta}  {r.name[:16]}{marker}")
    return "\n".join(lines)


def diff_text(diffstat: str, subject: str = "") -> str:
    """Render the last change: the commit subject (its intent) over the diffstat.
    Escapes git output so file paths containing Rich-markup characters (e.g.
    ``foo[bar].py``) can never break rendering."""
    if not diffstat:
        return ""
    head = f"[b]{escape(subject)}[/b]\n" if subject else "[b]Last change[/b]\n"
    return head + escape(diffstat)


def _rule_movement(s: CampaignState) -> list[tuple[int | None, str, float, float]]:
    """Rules that changed vs baseline as ``(number, name, base, now)`` tuples,
    largest absolute movement first. Rules without a baseline are skipped."""
    moved = []
    for r in s.all_rules:
        base = s.baseline_rules.get(r.number)
        if base is None or abs(r.score - base) < 0.05:
            continue
        moved.append((r.number, r.name, base, r.score))
    moved.sort(key=lambda t: abs(t[3] - t[2]), reverse=True)
    return moved


def summary_text(s: CampaignState) -> str:
    """A professional campaign wrap-up: grade transition, headline metrics,
    improved/reverted counts, trajectory, and the biggest per-rule movers.
    Pure (markup string) so it is testable without an event loop."""
    summ = s.summary
    base_g = grade_for(summ.baseline_score)
    final_g = grade_for(summ.final_score)
    gain = summ.total_gain
    sign = "+" if gain >= 0 else ""
    gain_col = _GREEN if gain > 0 else (_ROSE if gain < 0 else _MUTED)
    grade = (f"[{_MUTED}]{base_g}[/] [{_MUTED}]→[/] [b {_MINT}]{final_g}[/]"
             if final_g != base_g else f"[b {_MINT}]{final_g}[/]")
    best = summ.best_score if summ.best_score is not None else summ.final_score
    # Count from the ledger flags: a committed step is an improvement; a reverted
    # attempt is one the harness rolled back (score-delta counts hide these).
    improved = sum(1 for r in s.rows if not r.regression)
    reverted = sum(1 for r in s.rows if r.regression)

    lines = [
        f"[b {_LAVENDER}]MOSES · CAMPAIGN COMPLETE[/]",
        f"[{_MUTED}]{'─' * 44}[/]",
        "",
        f"  [{_MUTED}]Grade[/]        {grade}",
        f"  [{_MUTED}]Score[/]        [{_MUTED}]{summ.baseline_score}[/] "
        f"[{_MUTED}]→[/] [b]{summ.final_score}[/]   ([{gain_col}]{sign}{gain}[/])",
        f"  [{_MUTED}]Best[/]         [{_MINT}]{best}[/]",
        f"  [{_MUTED}]Iterations[/]   [b]{summ.iterations}[/]   "
        f"[{_GREEN}]↑ {improved} improved[/]   [{_ROSE}]↻ {reverted} reverted[/]",
        f"  [{_MUTED}]Trajectory[/]   [{_PERIWINKLE}]{s.sparkline or '—'}[/]",
    ]
    moved = _rule_movement(s)
    if moved:
        lines += ["", f"  [b {_LAVENDER}]Biggest movers[/]"]
        for number, name, base, now in moved[:5]:
            d = now - base
            lines.append(
                f"    [{_PEACH}]C{number:<2}[/] {name[:20]:<20} "
                f"[{_MUTED}]{base:5.1f}[/] → {now:5.1f}  [{_delta_colour(d)}]{d:+5.1f}[/]"
            )
    lines += ["", f"  [{_MUTED}]press q to quit[/]"]
    return "\n".join(lines)


class SummaryScreen(Screen):
    BINDINGS = [("q", "app.quit", "Quit")]
    CSS = """
    SummaryScreen { align: center middle; }
    #summary-card {
        width: 60; height: auto; padding: 1 3;
        border: round #c8a2ff; background: #1e1e2c;
    }
    """

    def __init__(self, state: CampaignState) -> None:
        super().__init__()
        self._body = summary_text(state)

    def compose(self) -> ComposeResult:
        yield Header()
        yield Static(self._body, id="summary-card")
        yield Footer()


class MosesLoopApp(App):
    CSS = """
    #stats { height: 4; padding: 0 1; border-bottom: solid #5ee8bf; }
    #current { height: 3; padding: 0 1; border-bottom: solid #ffc078; }
    #middle { height: 1fr; }
    #left { width: 2fr; }
    #right { width: 1fr; border-left: solid #c8a2ff; }
    #iterations { height: 2fr; }
    #diff { height: 1fr; padding: 0 1; }
    #breakdown { padding: 0 1; }
    #log { height: 10; border-top: solid #89b4ff; }
    Header { background: #2b2b3c; color: #c8a2ff; }
    Footer { background: #2b2b3c; color: #c8a2ff; }
    """
    BINDINGS = [
        ("q", "quit", "Quit"),
        ("up", "scroll_log(-1)", "Scroll log"),
        ("down", "scroll_log(1)", "Scroll log"),
    ]

    def __init__(self, *, state_dir, max_iterations: int, poll: float = 0.7):
        super().__init__()
        self._state_dir = Path(state_dir)
        self._max_iterations = max_iterations
        self._poll = poll
        self._log_seen = 0
        self._finished = False
        self._frame = 0

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        yield Static(id="stats")
        yield Static(id="current")
        with Horizontal(id="middle"):
            with Vertical(id="left"):
                yield DataTable(id="iterations")
                yield Static(id="diff")
            with VerticalScroll(id="right"):
                yield Static(id="breakdown")
        yield Log(id="log", highlight=False)
        yield Footer()

    def on_mount(self) -> None:
        table = self.query_one("#iterations", DataTable)
        table.add_columns("#", "Cmd", "Before", "After", "ΔViol", "")
        self.refresh_state()
        self.set_interval(self._poll, self.refresh_state)

    def refresh_state(self) -> None:
        # The dashboard must survive any render hiccup: an exception here would
        # kill the polling timer (and the whole app). Surface errors to the log
        # pane instead of crashing — upholds "the TUI never crashes on the loop".
        try:
            s = read_state(self._state_dir)
            self._frame += 1
            target = s.all_rules[0].name if s.all_rules else ""
            elapsed = (time.time() - s.current.started_at) if (s.current and s.current.started_at) else 0
            self.query_one("#stats", Static).update(stats_text(s, self._max_iterations))
            self.query_one("#current", Static).update(current_text(s.current, target, elapsed, self._frame))
            self._render_table(s)
            self.query_one("#breakdown", Static).update(breakdown_text(s))
            last_subject = s.rows[-1].subject if s.rows else ""
            self.query_one("#diff", Static).update(diff_text(s.last_diffstat, last_subject))
            self._render_log()
            if not self._finished and s.finished:
                self._finished = True
                self.push_screen(SummaryScreen(s))
        except Exception as exc:  # noqa: BLE001 — last-resort guard for the timer
            try:
                self.query_one("#log", Log).write_line(f"[dashboard] render error: {exc!r}")
            except Exception:
                pass

    def _render_table(self, s: CampaignState) -> None:
        table = self.query_one("#iterations", DataTable)
        table.clear()
        for r in s.rows:
            mark = (Text("revert", style=_ROSE) if r.regression
                    else Text("✓", style=_GREEN))
            if r.violations_after is None or r.violations_before is None:
                dv = ""
            else:
                dv = f"{r.violations_after - r.violations_before:+d}"
            table.add_row(str(r.iteration), r.commandment,
                          str(r.score_before), str(r.score_after), dv, mark)

    def _render_log(self) -> None:
        lines = read_log(self._state_dir)
        log = self.query_one("#log", Log)
        for line in lines[self._log_seen:]:
            log.write_line(line)
        self._log_seen = len(lines)

    def action_scroll_log(self, delta: int) -> None:
        log = self.query_one("#log", Log)
        log.scroll_relative(y=delta)
