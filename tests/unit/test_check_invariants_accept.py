"""The Iteration acceptance rule and measured-set ledger invariant."""

from __future__ import annotations

import subprocess
from pathlib import Path

from moses.loop_template.check_invariants import (
    _problems,
    accept_decision,
    measured_rules_of,
    measured_violations_of,
)


def _verdict(score, viol_by_rule):
    return {
        "score": score,
        "commandments": [
            {"number": n, "status": "measured", "violations": [{}] * v}
            for n, v in viol_by_rule.items()
        ],
    }


def test_accept_ok_when_improved():
    ok, reason = accept_decision(_verdict(50.0, {3: 2, 5: 1}), _verdict(55.0, {3: 1, 5: 1}))
    assert ok and reason == ""


def test_reject_when_measured_set_shrinks():
    before = _verdict(50.0, {3: 2, 5: 1})
    after = _verdict(60.0, {3: 1})          # rule 5 vanished; score "improved"
    ok, reason = accept_decision(before, after)
    assert not ok
    assert "5" in reason


def test_reject_on_score_drop():
    ok, _ = accept_decision(_verdict(50.0, {3: 0}), _verdict(49.0, {3: 0}))
    assert not ok


def test_reject_on_violation_rise():
    ok, _ = accept_decision(_verdict(50.0, {3: 0}), _verdict(50.0, {3: 2}))
    assert not ok


def test_non_measured_rules_do_not_count():
    # A rule with status not_measured/error/skipped contributes to neither the
    # measured set nor the violation count.
    verdict = {
        "score": 50.0,
        "commandments": [
            {"number": 3, "status": "measured", "violations": [{}]},
            {"number": 5, "status": "not_measured", "violations": [{}, {}]},
            {"number": 7, "status": "error", "violations": [{}]},
            {"number": 9, "status": "skipped", "violations": [{}]},
        ],
    }
    assert measured_rules_of(verdict) == [3]
    assert measured_violations_of(verdict) == 1


def _repo_with_commit(tmp_path: Path) -> str:
    def git(*args):
        subprocess.run(["git", *args], cwd=str(tmp_path), check=True, capture_output=True)

    git("init", "-q")
    git("config", "user.email", "t@t.co")
    git("config", "user.name", "tester")
    (tmp_path / "f.txt").write_text("x\n", encoding="utf-8")
    git("add", "-A")
    git("commit", "-qm", "init")
    return subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=str(tmp_path), check=True,
        capture_output=True, text=True,
    ).stdout.strip()


def _campaign(sha: str, with_measured: bool) -> dict:
    iterations = [
        {"iteration": 1, "commit": sha, "score_before": 50.0, "score_after": 55.0},
        {"iteration": 2, "commit": sha, "score_before": 55.0, "score_after": 60.0},
    ]
    if with_measured:
        iterations[0]["measured_rules"] = [3, 5]
        iterations[1]["measured_rules"] = [3]  # rule 5 vanished from the ledger
    return {
        "schema_version": 1,
        "baseline": {"score": 50.0},
        "iterations": iterations,
    }


def test_validate_flags_shrinking_measured_rules(tmp_path):
    sha = _repo_with_commit(tmp_path)
    problems = list(_problems(_campaign(sha, with_measured=True), tmp_path))
    assert any("measured" in p for p in problems)


def test_validate_tolerates_missing_measured_rules(tmp_path):
    # Legacy records without the measured_rules key must not be flagged.
    sha = _repo_with_commit(tmp_path)
    problems = list(_problems(_campaign(sha, with_measured=False), tmp_path))
    assert not any("measured" in p for p in problems)
