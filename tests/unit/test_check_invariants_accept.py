"""The Iteration acceptance rule and measured-set ledger invariant.

The Loop reads the strict Score: Suppressions raise ``score``, and an agent
that could raise the Loop's Score by writing ``# moses: ignore[CNN]`` would
be rewarded for hiding Violations rather than removing them."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

from moses.loop_template.check_invariants import (
    _problems,
    accept_decision,
    main,
    measured_rules_of,
    measured_violations_of,
)


def _verdict(score, viol_by_rule, *, score_with_suppressions=None, suppressed=0):
    """A schema-2 Verdict, as far as the Loop reads it: ``score`` is the
    strict Score, the one the Loop compares."""
    return {
        "schema_version": 2,
        "score": score if score_with_suppressions is None else score_with_suppressions,
        "strict_score": score,
        "suppressions": {"errors": [], "stale": [], "count": suppressed},
        "commandments": [
            {"number": n, "status": "measured", "violation_count": v}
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


def test_the_loop_compares_strict_scores():
    # A Score raised by suppressing while the strict Score fell is a drop.
    before = _verdict(50.0, {3: 1})
    after = _verdict(49.0, {3: 1}, score_with_suppressions=60.0, suppressed=1)
    ok, reason = accept_decision(before, after)
    assert not ok and "49.0" in reason


def test_an_iteration_that_only_adds_a_suppression_is_not_accepted(tmp_path):
    # The gaming move, on real Verdicts: excuse a Violation instead of fixing
    # it. The Score rises; the strict Score and the violation count do not,
    # and the Iteration is rejected for suppressing.
    from moses.engine import run

    def judged(source: str) -> dict:
        (tmp_path / "a.py").write_text(source, encoding="utf-8")
        return json.loads(json.dumps(run(tmp_path).to_dict()))

    honest = "def price(amount):\n    return amount * 1.17 + 42\n"
    before = judged(honest)
    after = judged(honest.replace("+ 42", "+ 42  # moses: ignore[C25]"))
    assert after["score"] > before["score"]  # what the move would buy
    assert after["strict_score"] == before["strict_score"]
    assert measured_violations_of(after) == measured_violations_of(before)
    ok, reason = accept_decision(before, after)
    assert not ok and "suppress" in reason


def test_removing_a_suppression_is_not_held_against_an_iteration():
    before = _verdict(50.0, {3: 1}, score_with_suppressions=55.0, suppressed=1)
    after = _verdict(52.0, {3: 0})
    assert accept_decision(before, after) == (True, "")


def test_reject_when_nothing_is_measured():
    # Deleting every source file must not pass for an improvement.
    ok, reason = accept_decision(_verdict(50.0, {3: 1}), _verdict(None, {}))
    assert not ok and "nothing measured" in reason


def test_the_loop_reads_what_the_engine_writes(tmp_path):
    # The Loop reads the Score, the violation counts and the MeasuredSet of a
    # real schema-2 Verdict, not of a hand-made one.
    from moses.engine import run

    (tmp_path / "a.py").write_text("def f(a, b, c, d, e):\n    return 42 * a\n", encoding="utf-8")
    verdict = json.loads(json.dumps(run(tmp_path).to_dict()))
    rows = [c for c in verdict["commandments"] if c["status"] == "measured"]
    assert measured_rules_of(verdict) == sorted(c["number"] for c in rows)
    assert measured_violations_of(verdict) == len(verdict["violations"]) > 0
    assert accept_decision(verdict, verdict) == (True, "")


def test_non_measured_rules_do_not_count():
    # A rule with status not_measured/error/skipped contributes to neither the
    # measured set nor the violation count.
    verdict = {
        "score": 50.0,
        "commandments": [
            {"number": 3, "status": "measured", "violation_count": 1},
            {"number": 5, "status": "not_measured", "violation_count": 2},
            {"number": 7, "status": "error", "violation_count": 1},
            {"number": 9, "status": "skipped", "violation_count": 1},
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


def test_validate_flags_shrink_to_empty(tmp_path):
    # An explicit empty set is a real set, not a legacy record: losing every
    # measured rule must be flagged, exactly like a partial shrink.
    sha = _repo_with_commit(tmp_path)
    campaign = _campaign(sha, with_measured=True)
    campaign["iterations"][1]["measured_rules"] = []
    problems = list(_problems(campaign, tmp_path))
    assert any("measured" in p for p in problems)


def test_accept_cli_contract(tmp_path, capsys):
    # ralph.sh depends on this exact surface: `accept --before f --after f`,
    # exit 0 + ACCEPT on stdout, exit 1 + REJECT reason on stderr.
    before = tmp_path / "before.json"
    after = tmp_path / "after.json"
    before.write_text(json.dumps(_verdict(50.0, {3: 2, 5: 1})), encoding="utf-8")

    after.write_text(json.dumps(_verdict(60.0, {3: 1})), encoding="utf-8")
    assert main(["accept", "--before", str(before), "--after", str(after)]) == 1
    assert "REJECT" in capsys.readouterr().err

    after.write_text(json.dumps(_verdict(55.0, {3: 1, 5: 1})), encoding="utf-8")
    assert main(["accept", "--before", str(before), "--after", str(after)]) == 0
    assert "ACCEPT" in capsys.readouterr().out


def test_record_cli_stamps_empty_measured_set(tmp_path):
    # `--measured-after ""` (flag supplied, zero measured rules) must write an
    # explicit [] — distinguishable from a legacy record with no key at all.
    campaign_file = tmp_path / "campaign.json"
    campaign_file.write_text(
        json.dumps({"schema_version": 1, "baseline": {"score": 50.0}, "iterations": []}),
        encoding="utf-8",
    )
    assert main([
        "record", "--campaign", str(campaign_file), "--iteration", "1",
        "--commit", "abc123", "--score-before", "50.0", "--score-after", "55.0",
        "--violations-before", "1", "--violations-after", "1",
        "--measured-after", "",
    ]) == 0
    recorded = json.loads(campaign_file.read_text(encoding="utf-8"))["iterations"][0]
    assert recorded["measured_rules"] == []
