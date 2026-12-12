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
from textual.css.query import NoMatches
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen, Screen
from textual.widgets import DataTable, Footer, Header, Log, Static

from . import prompts
from .commandments.descriptions import DESCRIPTIONS
from .loop_watch import (
    CampaignState,
    CurrentIteration,
    IterationRow,
    read_diff,
    read_log,
    read_state,
)
from .models import grade_for
from .tablets import tablet_of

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


def _tablet_name(number: int | None) -> str | None:
    try:
        return tablet_of(number).name
    except KeyError:
        return None


def commandment_detail(number: int | None, name: str, score: float,
                       baseline: float | None = None) -> str:
    """A full reference card for one Commandment: its live score and Δ-vs-baseline
    over the curated brief — heuristic, description, ideal/smell shapes,
    anti-patterns, and interactions. Every word is drawn from the packaged
    content (``descriptions`` + ``commandment_prompts.yaml`` + the Tablets); none
    is authored here. Pure markup string, testable without an event loop."""
    brief = prompts.brief_for(number) if number is not None else {}
    source = DESCRIPTIONS.get(number, ("", ""))[1] if number is not None else ""
    tablet = _tablet_name(number)
    heuristic = prompts.hint_for(number) if number is not None else ""

    cno = f"C{number}" if number is not None else "C?"
    meta = source or "—"
    if tablet is not None:
        meta = f"{meta}    ·    Tablet {tablet}"

    if baseline is None:
        score_line = f"  [b]{score:.1f}[/] / 100"
    else:
        d = score - baseline
        score_line = (f"  [b]{score:.1f}[/] / 100    [{_MUTED}]base {baseline:.1f}[/]"
                      f"  [{_delta_colour(d)}]{d:+.1f}[/]")

    lines = [
        f"[b {_LAVENDER}]{cno} · {escape(name)}[/]",
        f"[{_MUTED}]{escape(meta)}[/]",
        "",
        f"[{_MUTED}]Score[/]{score_line}",
    ]
    # Suppress the terse hint when it merely echoes the name (rules with no
    # curated one-liner fall back to the name).
    if heuristic and heuristic != name:
        lines += ["", f"[b {_MINT}]Rule of thumb[/]", f"  {escape(heuristic)}"]

    def _section(title: str, colour: str, value) -> None:
        if not value:
            return
        lines.append("")
        lines.append(f"[b {colour}]{title}[/]")
        if isinstance(value, list):
            lines.extend(f"  • {escape(str(item))}" for item in value)
        else:
            lines.append(f"  {escape(str(value).strip())}")

    _section("What it measures", _PERIWINKLE, brief.get("summary"))
    _section("Ideal shape", _GREEN, brief.get("target_shape"))
    _section("Smell", _ROSE, brief.get("violation_shape"))
    _section("Anti-patterns", _PEACH, brief.get("anti_patterns"))
    _section("Interactions", _LAVENDER, brief.get("interactions"))
    return "\n".join(lines)


def diff_text(diffstat: str, subject: str = "") -> str:
    """Render the selected iteration's change: the commit subject (its intent)
    over the diffstat, with a hint for the full-diff viewer. Escapes git output
    so file paths containing Rich-markup characters (e.g. ``foo[bar].py``) can
    never break rendering."""
    if not diffstat:
        return ""
    head = f"[b]{escape(subject)}[/b]\n" if subject else "[b]Last change[/b]\n"
    return head + escape(diffstat) + f"\n[{_MUTED}]↵ / d  full diff[/]"


def _diff_stat(full: str) -> str:
    """Just the file-change summary lines from a full diff (the ``a | 4 ++--``
    block), or a plain diffstat returned as-is. Stops before the first patch."""
    lines = []
    for line in full.splitlines():
        if line.startswith("diff "):
            break
        if "|" in line or "changed" in line:
            lines.append(line.strip())
    return "\n".join(lines).strip()


def diff_markup(raw: str) -> str:
    """Escape a unified diff and colour it for the full-diff viewer: additions
    green, removals rose, hunk headers periwinkle, file/index lines muted."""
    if not raw:
        return f"[{_MUTED}]no diff available[/]"
    out = []
    for line in raw.splitlines():
        e = escape(line)
        if line.startswith("+") and not line.startswith("+++"):
            out.append(f"[{_GREEN}]{e}[/]")
        elif line.startswith("-") and not line.startswith("---"):
            out.append(f"[{_ROSE}]{e}[/]")
        elif line.startswith("@@"):
            out.append(f"[{_PERIWINKLE}]{e}[/]")
        elif line.startswith(("diff ", "index ", "+++", "---")):
            out.append(f"[{_MUTED}]{e}[/]")
        else:
            out.append(e)
    return "\n".join(out)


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
    lines += ["", f"  [{_MUTED}]s / esc  detailed view      q  quit[/]"]
    return "\n".join(lines)


class SummaryScreen(Screen):
    BINDINGS = [
        ("q", "app.quit", "Quit"),
        ("s", "back", "Detailed view"),
        ("escape", "back", "Detailed view"),
        ("tab", "back", "Detailed view"),
    ]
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

    def action_back(self) -> None:
        """Return to the detailed dashboard (still live underneath)."""
        self.app.pop_screen()


class DiffScreen(ModalScreen):
    """A full-screen, scrollable, colourised diff for one iteration's commit.
    Overlays the dashboard; ``esc``/``q`` returns to it."""

    BINDINGS = [
        ("escape", "dismiss", "Close"),
        ("q", "dismiss", "Close"),
        ("up", "scroll_up", "Scroll"),
        ("down", "scroll_down", "Scroll"),
    ]
    CSS = """
    DiffScreen { align: center middle; }
    #diff-card {
        width: 90%; height: 90%; padding: 0 1;
        border: round #89b4ff; background: #16161f;
    }
    """

    def __init__(self, title: str, diff: str) -> None:
        super().__init__()
        self._title = title
        self._body = diff_markup(diff)

    def compose(self) -> ComposeResult:
        yield Header()
        with VerticalScroll(id="diff-card") as card:
            card.border_title = self._title
            yield Static(self._body)
        yield Footer()

    def action_scroll_up(self) -> None:
        self.query_one("#diff-card", VerticalScroll).scroll_relative(y=-3)

    def action_scroll_down(self) -> None:
        self.query_one("#diff-card", VerticalScroll).scroll_relative(y=3)


class CommandmentsScreen(ModalScreen):
    """An explorer for the measured Commandments: an arrow-navigable list on the
    left, a full reference card on the right that follows the selection. Overlays
    the dashboard; ``esc``/``q`` returns to it. Read-only snapshot of the state
    at open time (scores don't live-update here, like the diff viewer)."""

    BINDINGS = [
        ("escape", "dismiss", "Close"),
        ("q", "dismiss", "Close"),
    ]
    CSS = """
    CommandmentsScreen { align: center middle; }
    #cmd-card {
        width: 92%; height: 90%;
        border: round #ff8fa3; background: #16161f;
    }
    #cmd-list { width: 40%; height: 100%; border-right: solid #2b2b3c; }
    #cmd-detail { width: 60%; height: 100%; padding: 0 2; }
    #cmd-list > .datatable--cursor { background: #ff8fa3; color: #16161f; }
    """

    def __init__(self, state: CampaignState) -> None:
        super().__init__()
        self._state = state
        self._rules = state.all_rules

    def compose(self) -> ComposeResult:
        yield Header()
        with Horizontal(id="cmd-card") as card:
            card.border_title = "Commandments  ·  ↑↓ inspect  ·  esc close"
            yield DataTable(id="cmd-list")
            with VerticalScroll(id="cmd-detail"):
                yield Static(id="cmd-body")
        yield Footer()

    def on_mount(self) -> None:
        table = self.query_one("#cmd-list", DataTable)
        table.cursor_type = "row"
        table.zebra_stripes = True
        table.add_columns("Cmd", "Commandment", "Score", "Δ")
        for r in self._rules:
            base = self._state.baseline_rules.get(r.number)
            if base is None:
                delta = Text("—", style=_MUTED)
            else:
                d = r.score - base
                delta = Text(f"{d:+.1f}", style=_delta_colour(d))
            table.add_row(f"C{r.number}", (r.name or "")[:22], f"{r.score:5.1f}", delta)
        if self._rules:
            table.move_cursor(row=0)
            self._show(0)
        else:
            self.query_one("#cmd-body", Static).update(
                f"[{_MUTED}]No commandments measured yet — they appear once the "
                f"first judgement lands.[/]")
        table.focus()

    def _show(self, index: int) -> None:
        if not (0 <= index < len(self._rules)):
            return
        r = self._rules[index]
        base = self._state.baseline_rules.get(r.number)
        self.query_one("#cmd-body", Static).update(
            commandment_detail(r.number, r.name, r.score, base))

    def on_data_table_row_highlighted(self, event) -> None:
        self._show(event.cursor_row)


class MosesLoopApp(App):
    CSS = """
    Screen { background: #16161f; }
    #stats { height: 4; padding: 0 1; border: round #5ee8bf; border-title-color: #5ee8bf; }
    #current { height: 4; padding: 0 1; border: round #ffc078; border-title-color: #ffc078; }
    #middle { height: 1fr; }
    #left { width: 2fr; }
    #right { width: 1fr; padding: 0 1; border: round #ff8fa3; border-title-color: #ff8fa3; }
    #iterations { height: 2fr; border: round #c8a2ff; border-title-color: #c8a2ff; }
    #diff { height: 1fr; padding: 0 1; border: round #7fe882; border-title-color: #7fe882; }
    #breakdown { padding: 0; }
    #log { height: 9; border: round #89b4ff; border-title-color: #89b4ff; }
    DataTable > .datatable--cursor { background: #c8a2ff; color: #16161f; }
    Header { background: #2b2b3c; color: #c8a2ff; }
    Footer { background: #2b2b3c; color: #c8a2ff; }
    """
    BINDINGS = [
        ("q", "quit", "Quit"),
        ("d", "view_diff", "Full diff"),
        ("c", "explore_commandments", "Commandments"),
        ("s", "show_summary", "Summary"),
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
        self._had_rules = False
        self._frame = 0
        self._rows: tuple[IterationRow, ...] = ()
        self._sel: int | None = None
        self._diff_cache: dict[str, str] = {}
        self._state: CampaignState | None = None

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
        self.query_one("#stats").border_title = "Campaign"
        self.query_one("#current").border_title = "In flight"
        self.query_one("#right").border_title = "Commandments  (c inspect)"
        self.query_one("#diff").border_title = "Change"
        self.query_one("#log").border_title = "Log"
        table = self.query_one("#iterations", DataTable)
        table.border_title = "Iterations  (↑↓ select · ↵/d full diff)"
        table.cursor_type = "row"
        table.zebra_stripes = True
        table.add_columns("#", "Cmd", "Before", "After", "ΔViol", "")
        self.refresh_state()
        self.set_interval(self._poll, self.refresh_state)

    def refresh_state(self) -> None:
        # The dashboard must survive any render hiccup: an exception here would
        # kill the polling timer (and the whole app). Surface errors to the log
        # pane instead of crashing — upholds "the TUI never crashes on the loop".
        try:
            s = read_state(self._state_dir)
            self._state = s
            self._frame += 1
            target = s.all_rules[0].name if s.all_rules else ""
            elapsed = (time.time() - s.current.started_at) if (s.current and s.current.started_at) else 0
            self.query_one("#stats", Static).update(stats_text(s, self._max_iterations))
            self.query_one("#current", Static).update(current_text(s.current, target, elapsed, self._frame))
            self._render_table(s)
            self.query_one("#breakdown", Static).update(breakdown_text(s))
            self._render_diff_pane()
            self._render_log()
            if not self._had_rules and s.all_rules:
                self._had_rules = True
                self.refresh_bindings()  # surface the "Commandments" key
            if not self._finished and s.finished:
                self._finished = True
                self.refresh_bindings()  # surface the "Summary" key in the footer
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
        self._rows = s.rows
        # Keep the cursor stable across polls; default to the latest iteration.
        if not s.rows:
            self._sel = None
            return
        if self._sel is None or self._sel >= len(s.rows):
            self._sel = len(s.rows) - 1
        table.move_cursor(row=self._sel)

    def _full_diff(self, row: IterationRow) -> str:
        """The full diff for a row's commit (git), cached; falls back to the
        ledger's stored diffstat when there is no git (demo mode)."""
        key = row.commit or ""
        if key and key in self._diff_cache:
            return self._diff_cache[key]
        diff = read_diff(self._state_dir, row.commit) or row.diffstat
        if key:
            self._diff_cache[key] = diff
        return diff

    def _render_diff_pane(self) -> None:
        """The inline 'Change' pane follows the selected iteration: its subject
        over just the file-change stat, with a hint to open the full diff."""
        try:
            pane = self.query_one("#diff", Static)
        except NoMatches:
            return  # pane not mounted yet, or already gone (startup/teardown)
        if self._sel is None or not (0 <= self._sel < len(self._rows)):
            pane.update("")
            return
        row = self._rows[self._sel]
        pane.update(diff_text(_diff_stat(self._full_diff(row)), row.subject))

    def on_data_table_row_highlighted(self, event) -> None:
        # Only the iterations table drives the Change pane; ignore highlights that
        # bubble up from other tables (e.g. the Commandments explorer overlay).
        if event.data_table.id != "iterations":
            return
        self._sel = event.cursor_row
        self._render_diff_pane()

    def on_data_table_row_selected(self, event) -> None:
        if event.data_table.id != "iterations":
            return
        self._open_diff(event.cursor_row)

    def action_view_diff(self) -> None:
        table = self.query_one("#iterations", DataTable)
        self._open_diff(table.cursor_row)

    def check_action(self, action: str, parameters):  # type: ignore[override]
        """Only offer 'Summary' once the campaign has finished (there is one to
        show); every other binding is always available."""
        if action == "show_summary":
            return True if (self._state and self._state.finished) else None
        if action == "explore_commandments":
            return True if (self._state and self._state.all_rules) else None
        return True

    def action_show_summary(self) -> None:
        """Re-open the completion summary over the still-live detailed view."""
        if (self._state and self._state.finished
                and not isinstance(self.screen, SummaryScreen)):
            self.push_screen(SummaryScreen(self._state))

    def action_explore_commandments(self) -> None:
        """Open the Commandments explorer over the still-live dashboard."""
        if (self._state and self._state.all_rules
                and not isinstance(self.screen, CommandmentsScreen)):
            self.push_screen(CommandmentsScreen(self._state))

    def _open_diff(self, index: int) -> None:
        if not (0 <= index < len(self._rows)):
            return
        row = self._rows[index]
        title = f"Iteration {row.iteration} · {row.commandment} · {row.subject}".strip(" ·")
        self.push_screen(DiffScreen(title, self._full_diff(row)))

    def _render_log(self) -> None:
        lines = read_log(self._state_dir)
        log = self.query_one("#log", Log)
        for line in lines[self._log_seen:]:
            log.write_line(line)
        self._log_seen = len(lines)

    def action_scroll_log(self, delta: int) -> None:
        log = self.query_one("#log", Log)
        log.scroll_relative(y=delta)
