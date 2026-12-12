"""loop_watch: a pure, partial-file-tolerant reader of campaign state."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

from moses.loop_watch import read_diff, read_state, read_log, sparkline


def _write(state_dir: Path, campaign: dict, log: str = "", verdict: dict | None = None):
    state_dir.mkdir(parents=True, exist_ok=True)
    (state_dir / "campaign.json").write_text(json.dumps(campaign), encoding="utf-8")
    if log:
        (state_dir / "loop.log").write_text(log, encoding="utf-8")
    if verdict is not None:
        (state_dir / "verdict.json").write_text(json.dumps(verdict), encoding="utf-8")


def _campaign() -> dict:
    return {
        "schema_version": 1,
        "target_path": "src/",
        "branch": "moses/loop-x",
        "baseline": {"score": 80.0, "grade": "B", "violations": 100},
        "best": {"score": 84.0, "grade": "A"},
        "iterations": [
            {"iteration": 1, "score_before": 80.0, "score_after": 82.0,
             "violations_before": 100, "violations_after": 94, "grade_after": "B",
             "commit": "abc123"},
            {"iteration": 2, "score_before": 82.0, "score_after": 84.0,
             "violations_before": 94, "violations_after": 90, "grade_after": "A",
             "commit": "def456"},
        ],
    }


def test_sparkline_handles_empty_and_flat():
    assert sparkline([]) == ""
    assert sparkline([5.0, 5.0, 5.0]) == "▁▁▁"


def test_read_state_parses_rows_and_scores(tmp_path):
    sd = tmp_path / ".moses"
    _write(sd, _campaign())
    s = read_state(sd)
    assert s.exists is True
    assert s.target_path == "src/"
    assert s.baseline_score == 80.0 and s.best_score == 84.0
    assert [r.iteration for r in s.rows] == [1, 2]
    assert s.scores == (80.0, 82.0, 84.0)
    assert s.total_gain == 4.0
    assert len(s.sparkline) == 3


def test_summary_counts_improving(tmp_path):
    sd = tmp_path / ".moses"
    _write(sd, _campaign())
    summ = read_state(sd).summary
    assert summ.iterations == 2
    assert summ.improving == 2 and summ.regressing == 0
    assert summ.total_gain == 4.0


def test_weakest_rules_from_verdict(tmp_path):
    sd = tmp_path / ".moses"
    verdict = {"commandments": [
        {"number": 16, "name": "DRY", "score": 0.0, "status": "measured"},
        {"number": 12, "name": "Low cognitive complexity", "score": 100.0, "status": "measured"},
        {"number": 4, "name": "Layers", "score": None, "status": "not_measured"},
    ]}
    _write(sd, _campaign(), verdict=verdict)
    s = read_state(sd)
    assert s.weakest_rules[0].number == 16 and s.weakest_rules[0].score == 0.0
    assert all(r.number != 4 for r in s.weakest_rules)  # not_measured excluded


def test_log_tail_and_read_log(tmp_path):
    sd = tmp_path / ".moses"
    _write(sd, _campaign(), log="line1\nline2\nline3\n")
    assert read_log(sd) == ("line1", "line2", "line3")
    assert read_state(sd).log_tail[-1] == "line3"


def test_missing_campaign_is_not_exists(tmp_path):
    sd = tmp_path / ".moses"
    sd.mkdir()
    assert read_state(sd).exists is False


def test_malformed_campaign_does_not_raise(tmp_path):
    sd = tmp_path / ".moses"
    sd.mkdir()
    (sd / "campaign.json").write_text("{not json", encoding="utf-8")
    s = read_state(sd)  # must not raise
    assert s.exists is False


def test_commandment_parsed_from_commit_subject_absent_without_git(tmp_path):
    # No git repo at tmp_path -> subjects empty -> commandment falls back to "—".
    sd = tmp_path / ".moses"
    _write(sd, _campaign())
    assert all(r.commandment == "—" for r in read_state(sd).rows)


def test_truthy_non_dict_campaign_does_not_raise(tmp_path):
    sd = tmp_path / ".moses"
    sd.mkdir()
    (sd / "campaign.json").write_text("[1, 2, 3]", encoding="utf-8")
    s = read_state(sd)  # must not raise
    assert s.exists is False


def test_non_dict_verdict_does_not_raise(tmp_path):
    sd = tmp_path / ".moses"
    _write(sd, _campaign())
    (sd / "verdict.json").write_text("[1, 2, 3]", encoding="utf-8")
    s = read_state(sd)  # must not raise via _weakest_rules
    assert s.weakest_rules == ()


def test_partial_iteration_missing_score_after(tmp_path):
    sd = tmp_path / ".moses"
    campaign = _campaign()
    campaign["iterations"].append({
        "iteration": 3, "score_before": 84.0, "score_after": None,
        "violations_before": 90, "violations_after": None, "commit": None,
    })
    _write(sd, campaign)
    s = read_state(sd)  # must not raise on a mid-append iteration
    assert s.scores == (80.0, 82.0, 84.0)  # None score_after skipped
    assert s.summary.iterations == 3
    assert s.summary.improving == 2  # only the two complete improving iters


def test_current_iteration_from_status(tmp_path):
    sd = tmp_path / ".moses"
    _write(sd, _campaign())
    (sd / "status.json").write_text(json.dumps({
        "iteration": 2, "max_iterations": 10, "phase": "engine",
        "before_score": 82.0, "before_violations": 94, "started_at": 1719800000,
    }), encoding="utf-8")
    cur = read_state(sd).current
    assert cur is not None and cur.iteration == 2 and cur.phase == "engine"
    assert cur.before_score == 82.0


def test_current_none_when_done_or_missing(tmp_path):
    sd = tmp_path / ".moses"
    _write(sd, _campaign())
    assert read_state(sd).current is None  # no status.json
    (sd / "status.json").write_text(json.dumps({"iteration": 1, "max_iterations": 1,
        "phase": "done", "before_score": None, "before_violations": None,
        "started_at": 1}), encoding="utf-8")
    assert read_state(sd).current is None  # phase == done


def test_all_rules_and_baseline_rules(tmp_path):
    sd = tmp_path / ".moses"
    campaign = _campaign()
    campaign["baseline"]["commandments"] = {"16": 0.0, "12": 90.0, "11": 100.0}
    verdict = {"commandments": [
        {"number": 16, "name": "DRY", "score": 10.0, "status": "measured"},
        {"number": 12, "name": "Cog", "score": 100.0, "status": "measured"},
        {"number": 11, "name": "Small", "score": 100.0, "status": "measured"},
    ]}
    _write(sd, campaign, verdict=verdict)
    s = read_state(sd)
    assert len(s.all_rules) == 3  # not truncated to 6
    assert s.all_rules[0].number == 16  # weakest first
    assert s.baseline_rules == {16: 0.0, 12: 90.0, 11: 100.0}


def test_malformed_status_tolerated(tmp_path):
    sd = tmp_path / ".moses"
    _write(sd, _campaign())
    (sd / "status.json").write_text("{bad", encoding="utf-8")
    assert read_state(sd).current is None  # must not raise


def test_baseline_rules_tolerates_garbage_values(tmp_path):
    # a non-numeric baseline score must not break the reader's never-raise contract
    sd = tmp_path / ".moses"
    campaign = _campaign()
    campaign["baseline"]["commandments"] = {"16": "oops", "12": 90.0}
    _write(sd, campaign)
    s = read_state(sd)  # must not raise
    assert s.baseline_rules == {12: 90.0}  # bad entry skipped, good one kept


def test_finished_true_only_when_status_done(tmp_path):
    sd = tmp_path / ".moses"
    _write(sd, _campaign())
    assert read_state(sd).finished is False  # no status.json
    (sd / "status.json").write_text(json.dumps({"phase": "engine"}), encoding="utf-8")
    assert read_state(sd).finished is False  # mid-run
    (sd / "status.json").write_text(json.dumps({"phase": "done"}), encoding="utf-8")
    assert read_state(sd).finished is True   # completed


def _git_repo(tmp_path: Path) -> tuple[Path, str]:
    """A worktree with one commit; returns (state_dir, commit sha)."""
    wt = tmp_path / "wt"
    (wt / ".moses").mkdir(parents=True)

    def run(*args):
        subprocess.run(["git", *args], cwd=wt, check=True, capture_output=True)

    run("init", "-q")
    run("config", "user.email", "t@example.com")
    run("config", "user.name", "Tester")
    (wt / "f.py").write_text("a = 1\n", encoding="utf-8")
    run("add", "f.py")
    run("commit", "-qm", "moses: C25 add f")
    sha = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=wt, capture_output=True, text=True
    ).stdout.strip()
    return wt / ".moses", sha


def test_read_diff_returns_patch_and_is_tolerant(tmp_path):
    sd, sha = _git_repo(tmp_path)
    out = read_diff(sd, sha)
    assert "f.py" in out and "+a = 1" in out       # the patch is present
    assert "moses: C25 add f" in out               # subject header
    assert read_diff(sd, None) == ""               # no commit
    assert read_diff(sd, "deadbeef") == ""         # unknown commit → no raise


def test_rows_take_subject_commandment_and_diffstat_from_git(tmp_path):
    sd, sha = _git_repo(tmp_path)
    campaign = _campaign()
    campaign["iterations"] = [{"iteration": 1, "score_before": 80.0, "score_after": 82.0,
                               "commit": sha, "subject": "stale C3", "diffstat": "stale"},
                              {"iteration": 2, "commit": None}]
    _write(sd, campaign)
    s = read_state(sd)
    assert s.rows[0].subject == "moses: C25 add f"   # git wins over the stored subject
    assert s.rows[0].commandment == "C25"
    assert "f.py" in s.last_diffstat                  # the last commit's stat, via git
    assert "stale" not in s.last_diffstat


def test_ledger_fallbacks_without_git(tmp_path):
    # Demo mode: no repo, so subjects and the diffstat come from the ledger itself.
    sd = tmp_path / ".moses"
    campaign = _campaign()
    campaign["iterations"][0]["subject"] = "moses: C7 tidy"
    campaign["iterations"][0]["diffstat"] = "first"
    campaign["iterations"][1]["diffstat"] = "last"
    campaign["iterations"].append({"iteration": 3, "commit": "fff999", "diffstat": None})
    _write(sd, campaign)
    s = read_state(sd)
    assert (s.rows[0].subject, s.rows[0].commandment) == ("moses: C7 tidy", "C7")
    assert (s.rows[1].subject, s.rows[1].commandment) == ("", "—")
    assert s.rows[2].diffstat == ""                   # a null stat reads as empty
    assert s.last_diffstat == ""                      # the LAST iteration's stored stat
    campaign["iterations"].pop()
    _write(sd, campaign)
    assert read_state(sd).last_diffstat == "last"


def test_row_fields_default_for_a_sparse_record(tmp_path):
    sd = tmp_path / ".moses"
    _write(sd, {"iterations": [{"regression": 1}]})
    row = read_state(sd).rows[0]
    assert (row.iteration, row.score_before, row.score_after, row.commit) == (0, None, None, None)
    assert (row.violations_before, row.violations_after, row.grade_after) == (None, None, None)
    assert row.regression is True and row.subject == "" and row.diffstat == ""


def test_null_sections_and_missing_target_path_tolerated(tmp_path):
    sd = tmp_path / ".moses"
    _write(sd, {"baseline": None, "best": None, "iterations": None})
    s = read_state(sd)
    assert s.exists is True and s.target_path == "src/" and s.branch is None
    assert (s.baseline_score, s.baseline_grade, s.best_score, s.best_grade) == (None,) * 4
    assert s.rows == () and s.scores == () and s.baseline_rules == {}
    assert s.last_diffstat == ""


def test_missing_campaign_still_reports_live_files(tmp_path):
    sd = tmp_path / ".moses"
    sd.mkdir()
    (sd / "loop.log").write_text("hello\n", encoding="utf-8")
    (sd / "status.json").write_text(json.dumps({"phase": "done"}), encoding="utf-8")
    (sd / "verdict.json").write_text(json.dumps({"commandments": [
        {"number": 1, "name": "A", "score": 5.0, "status": "measured"}]}), encoding="utf-8")
    s = read_state(sd)
    assert s.exists is False and s.target_path == "" and s.branch is None
    assert s.rows == () and s.scores == () and s.baseline_rules == {}
    assert s.finished is True and s.current is None
    assert s.log_tail == ("hello",) and [r.number for r in s.all_rules] == [1]
    assert s.last_diffstat == "" and s.baseline_score is None and s.best_grade is None


def test_rules_come_from_the_newest_verdict_and_weakest_is_six(tmp_path):
    import os

    sd = tmp_path / ".moses"
    older = {"commandments": [
        {"number": n, "name": f"R{n}", "score": float(n), "status": "measured"} for n in range(1, 9)
    ]}
    newer = {"commandments": [{"number": 99, "name": "New", "score": None, "status": "measured"}]}
    _write(sd, _campaign(), verdict=older)
    s = read_state(sd)  # only verdict.json exists
    assert [r.number for r in s.weakest_rules] == [1, 2, 3, 4, 5, 6]
    assert len(s.all_rules) == 8
    (sd / "after.json").write_text(json.dumps(newer), encoding="utf-8")
    os.utime(sd / "verdict.json", (1_000_000, 1_000_000))
    s = read_state(sd)
    assert [(r.number, r.score) for r in s.all_rules] == [(99, 0.0)]  # None score reads 0.0
    os.utime(sd / "after.json", (500_000, 500_000))
    assert [r.number for r in read_state(sd).all_rules][0] == 1       # verdict.json is newer


def test_current_iteration_defaults_for_missing_fields(tmp_path):
    sd = tmp_path / ".moses"
    _write(sd, _campaign())
    (sd / "status.json").write_text(json.dumps({"phase": "engine"}), encoding="utf-8")
    cur = read_state(sd).current
    assert cur is not None
    assert (cur.iteration, cur.max_iterations, cur.phase) == (0, 0, "engine")
    assert (cur.before_score, cur.before_violations, cur.started_at) == (None, None, None)
