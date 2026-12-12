"""loop_demo: the scripted fake campaign that drives --demo."""

from __future__ import annotations

import json

from moses.loop_demo import DemoDriver, demo_script
from moses.loop_watch import read_state


def test_demo_script_progresses_and_finishes():
    frames = demo_script()
    assert len(frames) >= 5
    # iteration count is monotonically non-decreasing across frames
    counts = [len(f.campaign["iterations"]) for f in frames]
    assert counts == sorted(counts)
    assert counts[-1] == 20  # a long, 20-iteration arc
    assert frames[-1].status["phase"] == "done"  # ends complete
    # at least one recorded regression (a reverted iteration) for realism
    final = frames[-1].campaign["iterations"]
    assert sum(1 for it in final if it["regression"]) >= 3


def test_demo_iterations_carry_full_patches():
    # Every non-reverted iteration ships a full unified diff so the dashboard's
    # diff viewer has real, colourisable content (no git in demo mode).
    final = demo_script()[-1].campaign["iterations"]
    committed = [it for it in final if not it["regression"]]
    assert len(committed) >= 15
    for it in committed:
        d = it["diffstat"]
        assert "|" in d.splitlines()[0]        # a stat summary line
        assert "diff --git" in d               # a real patch follows
        assert "@@" in d                        # with hunk headers
        assert any(ln.startswith("+") for ln in d.splitlines())
        assert any(ln.startswith("-") for ln in d.splitlines())


def test_demo_frames_are_valid_campaign_state(tmp_path):
    driver = DemoDriver(tmp_path / ".moses")
    # write the last frame and confirm the real reader parses it fully
    driver.write_frame(driver.frames[-1])
    s = read_state(tmp_path / ".moses")
    assert s.exists is True
    assert s.finished is True  # terminal frame is phase=done
    assert len(s.rows) >= 4
    assert s.all_rules and s.baseline_rules  # per-rule movement available
    # commandment column populated from the ledger subject (no git in demo)
    assert any(r.commandment.startswith("C") for r in s.rows)


def test_demo_driver_writes_initial_frame_on_start(tmp_path):
    driver = DemoDriver(tmp_path / ".moses", interval=0.01)
    try:
        driver.start()
        camp = json.loads((tmp_path / ".moses" / "campaign.json").read_text())
        assert camp["baseline"]["score"] == 78.0
    finally:
        driver.stop()


def test_demo_diffs_speak_the_current_scoring_vocabulary():
    # The demo is what a newcomer sees first: a diff editing Weights, gamma
    # or the MVP set teaches a scoring engine Score v3 removed.
    final = demo_script()[-1].campaign["iterations"]
    patches = "\n".join(it["diffstat"] for it in final).lower()
    for retired in ("weights", "gamma", "mvp_commandments"):
        assert retired not in patches
