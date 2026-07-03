"""loop_tui: pure render helpers + a Textual smoke test."""

from __future__ import annotations

import json
from pathlib import Path

from moses.loop_tui import (
    MosesLoopApp,
    _diff_stat,
    bar,
    breakdown_text,
    commandment_detail,
    current_text,
    diff_markup,
    diff_text,
    stats_text,
    summary_text,
)
from moses.loop_watch import CurrentIteration, read_state


def _fixture(tmp_path: Path) -> Path:
    sd = tmp_path / ".moses"
    sd.mkdir(parents=True)
    (sd / "campaign.json").write_text(json.dumps({
        "target_path": "src/", "branch": "moses/loop-x",
        "baseline": {"score": 80.0, "grade": "B", "violations": 100},
        "best": {"score": 84.0, "grade": "A"},
        "iterations": [
            {"iteration": 1, "score_before": 80.0, "score_after": 84.0,
             "violations_before": 100, "violations_after": 90, "grade_after": "A",
             "commit": "abc"},
        ],
    }), encoding="utf-8")
    (sd / "loop.log").write_text("hello\nworld\n", encoding="utf-8")
    (sd / "verdict.json").write_text(json.dumps({"commandments": [
        {"number": 16, "name": "DRY", "score_contribution": 0.0, "status": "measured"},
    ]}), encoding="utf-8")
    return sd


def test_bar_fills_proportionally():
    assert bar(100, width=10) == "█" * 10
    assert bar(0, width=10) == "·" * 10
    assert bar(50, width=10).count("█") == 5


def test_stats_text_includes_key_numbers(tmp_path):
    s = read_state(_fixture(tmp_path))
    text = stats_text(s, max_iterations=10)
    assert "80.0" in text and "84.0" in text and "1/10" in text


def test_stats_text_waiting_when_no_campaign(tmp_path):
    sd = tmp_path / ".moses"
    sd.mkdir()
    s = read_state(sd)
    assert "waiting" in stats_text(s, max_iterations=10).lower()


def test_breakdown_text_lists_weakest(tmp_path):
    s = read_state(_fixture(tmp_path))
    assert "C16" in breakdown_text(s) and "DRY" in breakdown_text(s)


def test_current_text_idle_when_none():
    assert "idle" in current_text(None, "", 0, 0).lower()


def test_current_text_shows_phase_and_target():
    cur = CurrentIteration(iteration=4, max_iterations=10, phase="engine",
                           before_score=84.0, before_violations=61, started_at=1)
    out = current_text(cur, "C14 Shallow nesting", 23, 3)
    assert "4/10" in out and "engine" in out and "C14" in out and "23" in out


def test_breakdown_shows_delta_and_target(tmp_path):
    sd = tmp_path / ".moses"
    campaign = json.loads((_fixture(tmp_path) / "campaign.json").read_text())
    campaign["baseline"]["commandments"] = {"16": 0.0, "12": 100.0}
    verdict = {"commandments": [
        {"number": 16, "name": "DRY", "score_contribution": 10.0, "status": "measured"},
        {"number": 12, "name": "Cog", "score_contribution": 100.0, "status": "measured"},
    ]}
    (sd / "campaign.json").write_text(json.dumps(campaign), encoding="utf-8")
    (sd / "verdict.json").write_text(json.dumps(verdict), encoding="utf-8")
    s = read_state(sd)
    out = breakdown_text(s)
    assert "C16" in out and "C12" in out
    assert "+10.0" in out       # 10.0 now vs 0.0 baseline
    assert "◀" in out           # target marker on the weakest (C16)


def test_diff_text_escapes_markup():
    # git output may contain Rich-markup chars (e.g. a path like foo[bar].py);
    # they must be escaped so rendering can never raise on them.
    out = diff_text("foo[bar].py | 2 +-")
    assert "[b]Last change[/b]" in out
    assert "\\[bar]" in out  # the path's bracket is escaped, not parsed
    assert "full diff" in out  # hint to the detail viewer
    assert diff_text("") == ""


def test_diff_stat_extracts_summary_before_patch():
    full = ("moses: C25 name magic numbers\n\n"
            " src/foo.py | 4 ++--\n"
            " 1 file changed, 2 insertions(+), 2 deletions(-)\n\n"
            "diff --git a/src/foo.py b/src/foo.py\n@@ -1 +1 @@\n-old\n+new\n")
    stat = _diff_stat(full)
    assert "src/foo.py | 4 ++--" in stat
    assert "1 file changed" in stat
    assert "diff --git" not in stat and "@@" not in stat
    # a plain diffstat (demo mode) survives unchanged
    assert _diff_stat("src/e.py | 4 ++--") == "src/e.py | 4 ++--"


def test_diff_markup_colours_and_escapes():
    out = diff_markup("@@ -1 +1 @@\n-old\n+new[x]\n")
    assert "[#7fe882]" in out          # green add line
    assert "[#ff8fa3]" in out          # rose remove line
    assert "[#89b4ff]" in out          # periwinkle hunk header
    assert "\\[x]" in out              # markup in the diff is escaped
    assert "no diff" in diff_markup("")


def test_commandment_detail_includes_score_heuristic_and_theory():
    # C12 has a curated YAML brief and a book/source attribution — the card must
    # surface the live score+Δ, the heuristic, the description, both shapes,
    # anti-patterns, and interactions, all from existing content.
    out = commandment_detail(12, "Low cognitive complexity", 70.0, 62.0)
    assert "C12" in out and "Low cognitive complexity" in out
    assert "70.0" in out and "+8.0" in out          # live score + Δ vs baseline
    assert "base 62.0" in out
    assert "SonarSource" in out                       # theory / source attribution
    assert "weight" in out                            # weight from config
    assert "Rule of thumb" in out                     # the terse heuristic
    assert "cognitive complexity" in out.lower()      # description (YAML summary)
    assert "Ideal shape" in out and "Smell" in out    # target/violation shapes
    assert "Anti-patterns" in out
    assert "Interactions" in out


def test_commandment_detail_without_baseline_omits_delta():
    out = commandment_detail(16, "DRY", 40.0, None)
    assert "40.0" in out
    # no baseline → no "base …" label or Δ in the score header
    header = out.split("Rule of thumb")[0]
    assert "base" not in header


def test_commandment_detail_falls_back_without_curated_brief():
    # C4 has no YAML brief and no terse hint — the card must still render its
    # name, live score, and source without inventing sections or raising.
    out = commandment_detail(4, "Layers add abstraction", 50.0, None)
    assert "C4" in out and "Layers add abstraction" in out
    assert "50.0" in out
    assert "Ousterhout" in out
    assert "Ideal shape" not in out and "Anti-patterns" not in out
    # the hint falls back to the name, so no redundant "Rule of thumb" echo
    assert "Rule of thumb" not in out


def _cmd_fixture(tmp_path: Path) -> Path:
    """A live (unfinished) campaign with two measured rules and a baseline map,
    so the Commandments explorer has rows to navigate and Δs to show."""
    sd = tmp_path / ".moses"
    sd.mkdir()
    (sd / "campaign.json").write_text(json.dumps({
        "target_path": "src/", "branch": "moses/loop-x",
        "baseline": {"score": 78.0, "grade": "B",
                     "commandments": {"16": 20.0, "12": 60.0}},
        "best": {"score": 80.0, "grade": "A"},
        "iterations": [
            {"iteration": 1, "score_before": 78.0, "score_after": 80.0,
             "commit": "a", "subject": "moses: C16 DRY"},
        ],
    }), encoding="utf-8")
    (sd / "verdict.json").write_text(json.dumps({"commandments": [
        {"number": 16, "name": "DRY", "score_contribution": 40.0, "status": "measured"},
        {"number": 12, "name": "Low cognitive complexity",
         "score_contribution": 70.0, "status": "measured"},
    ]}), encoding="utf-8")
    return sd


async def test_commandments_explorer_navigates_and_shows_detail(tmp_path):
    from moses.loop_tui import CommandmentsScreen
    from textual.widgets import Static
    sd = _cmd_fixture(tmp_path)
    app = MosesLoopApp(state_dir=sd, max_iterations=10)
    async with app.run_test() as pilot:
        await pilot.pause()
        await pilot.press("c")
        await pilot.pause()
        assert isinstance(app.screen, CommandmentsScreen)
        # weakest-first → C16 (40) highlighted before C12 (70)
        first = str(app.screen.query_one("#cmd-body", Static).content)
        assert "C16" in first and "DRY" in first
        await pilot.press("down")
        await pilot.pause()
        second = str(app.screen.query_one("#cmd-body", Static).content)
        assert "C12" in second and second != first
        await pilot.press("escape")
        await pilot.pause()
        assert not isinstance(app.screen, CommandmentsScreen)


def _summary_fixture(tmp_path: Path) -> Path:
    sd = tmp_path / ".moses"
    sd.mkdir()
    (sd / "campaign.json").write_text(json.dumps({
        "target_path": "src/", "branch": "moses/loop-x",
        "baseline": {"score": 78.0, "grade": "B",
                     "commandments": {"16": 0.0, "25": 22.4}},
        "best": {"score": 84.9, "grade": "A"},
        "iterations": [
            {"iteration": 1, "score_before": 78.0, "score_after": 81.0,
             "grade_after": "A", "commit": "a", "subject": "moses: C16 DRY"},
            {"iteration": 2, "score_before": 81.0, "score_after": 81.0,
             "grade_after": "A", "regression": True, "commit": "b"},
            {"iteration": 3, "score_before": 81.0, "score_after": 84.9,
             "grade_after": "A", "commit": "c", "subject": "moses: C25"},
        ],
    }), encoding="utf-8")
    (sd / "verdict.json").write_text(json.dumps({"commandments": [
        {"number": 16, "name": "DRY", "score_contribution": 40.0, "status": "measured"},
        {"number": 25, "name": "No magic numbers", "score_contribution": 55.0,
         "status": "measured"},
    ]}), encoding="utf-8")
    (sd / "status.json").write_text(json.dumps({"phase": "done"}), encoding="utf-8")
    return sd


def test_summary_text_reports_transition_counts_and_movers(tmp_path):
    s = read_state(_summary_fixture(tmp_path))
    out = summary_text(s)
    assert "COMPLETE" in out
    assert "78.0" in out and "84.9" in out          # baseline → final
    assert "+6.9" in out                             # total gain
    assert "B" in out and "A" in out                 # grade transition
    assert "2 improved" in out and "1 reverted" in out
    assert "C16" in out and "+40.0" in out           # biggest mover vs baseline


def test_summary_text_handles_empty_campaign():
    # Defensive: a finished-but-empty state must not raise.
    from moses.loop_watch import CampaignState
    empty = CampaignState(
        exists=True, target_path="src/", branch=None,
        baseline_score=None, baseline_grade=None, best_score=None, best_grade=None,
        rows=(), scores=(), weakest_rules=(), all_rules=(), baseline_rules={},
        current=None, finished=True, log_tail=(), last_diffstat="",
    )
    out = summary_text(empty)
    assert "COMPLETE" in out


async def test_summary_screen_mounts(tmp_path):
    from moses.loop_tui import SummaryScreen
    s = read_state(_summary_fixture(tmp_path))
    app = MosesLoopApp(state_dir=tmp_path / ".moses", max_iterations=10)
    async with app.run_test() as pilot:
        screen = SummaryScreen(s)
        await app.push_screen(screen)
        await pilot.pause()
        from textual.widgets import Static
        card = screen.query_one("#summary-card", Static)
        assert "COMPLETE" in str(card.content)


async def test_summary_toggles_with_detailed_view_after_finish(tmp_path):
    from moses.loop_tui import SummaryScreen
    sd = _summary_fixture(tmp_path)  # status.json phase == "done"
    app = MosesLoopApp(state_dir=sd, max_iterations=10)
    async with app.run_test() as pilot:
        await pilot.pause()
        assert isinstance(app.screen, SummaryScreen)   # auto-shown on completion
        await pilot.press("escape")
        await pilot.pause()
        assert not isinstance(app.screen, SummaryScreen)  # back to the detailed view
        # the detailed view is intact underneath (its rich widgets still render)
        from textual.widgets import Static
        assert "baseline" in str(app.query_one("#stats", Static).content)
        await pilot.press("s")
        await pilot.pause()
        assert isinstance(app.screen, SummaryScreen)   # reopened on demand


async def test_selection_follows_pane_and_opens_diff(tmp_path):
    sd = tmp_path / ".moses"
    sd.mkdir()
    (sd / "campaign.json").write_text(json.dumps({
        "target_path": "src/", "branch": "moses/loop-x",
        "baseline": {"score": 80.0, "grade": "B"},
        "best": {"score": 84.0, "grade": "A"},
        "iterations": [
            {"iteration": 1, "score_before": 80.0, "score_after": 84.0,
             "commit": "c1", "subject": "moses: C16 DRY",
             "diffstat": "src/e.py | 4 ++--"},
        ],
    }), encoding="utf-8")
    app = MosesLoopApp(state_dir=sd, max_iterations=10)
    async with app.run_test() as pilot:
        await pilot.pause()
        from textual.widgets import Static
        # inline Change pane follows the selected iteration (demo diffstat fallback)
        assert "src/e.py" in str(app.query_one("#diff", Static).content)
        # 'd' opens the full-diff modal for the selected row
        await pilot.press("d")
        await pilot.pause()
        from moses.loop_tui import DiffScreen
        assert isinstance(app.screen, DiffScreen)


async def test_app_mounts_and_renders(tmp_path):
    sd = _fixture(tmp_path)
    app = MosesLoopApp(state_dir=sd, max_iterations=10)
    async with app.run_test() as pilot:
        await pilot.pause()
        from textual.widgets import Static
        stats = app.query_one("#stats", Static)
        assert "baseline" in str(stats.content)
