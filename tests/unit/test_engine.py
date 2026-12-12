"""Engine: the Score is the mean of the Tablets; the Verdict is schema 2."""

from __future__ import annotations

import json

import pytest

from moses.config import Config
from moses.engine import hotspots, run, tablet_mean
from moses.models import TabletResult, Violation, grade_for
from moses.tablets import TABLETS, tablet_of

LONG = "def long_one():\n" + "".join(f"    x{i} = {i}\n" for i in range(60)) + "    return x0\n"
SHORT = "def short():\n    return 1\n"


def _write(root, files):
    for relpath, text in files.items():
        path = root / relpath
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return root


def test_run_on_good_scores_high(fixtures_dir):
    # The fixture has no tests, so its Tests Tablet reads 0 (a codebase with no
    # tests scores 0 on Tests): six clean Tablets of seven still earn a B.
    verdict = run(fixtures_dir / "good_example")
    tests = [t for t in verdict.tablets if t.name == "Tests"]
    assert [t.score for t in tests] == [0.0]
    assert verdict.score > 65
    assert verdict.grade == "B"


def test_run_on_bad_scores_lower_than_good(fixtures_dir):
    bad = run(fixtures_dir / "bad_example")
    good = run(fixtures_dir / "good_example")
    assert bad.score < good.score


def test_the_score_is_the_unweighted_mean_of_the_measured_tablets(fixtures_dir):
    verdict = run(fixtures_dir / "bad_example")
    measured = [t.score for t in verdict.tablets if t.status == "measured"]
    assert len(measured) == len(TABLETS)
    assert verdict.score == pytest.approx(sum(measured) / len(measured))
    assert verdict.grade == grade_for(verdict.score)


def test_a_tablet_that_is_not_measured_does_not_count():
    # A Tablet out of the mean must not pad it with a free 100 (nor a 0).
    tablets = [
        TabletResult("Complexity", "measured", 0.5, 40.0),
        TabletResult("Clarity", "measured", 0.1, 80.0),
        TabletResult("Tests", "not_measured"),
        TabletResult("Hygiene", "error"),
    ]
    assert tablet_mean(tablets) == 60.0


def test_nothing_measured_has_no_score(tmp_path):
    # No score is better than a perfect score computed from nothing.
    assert tablet_mean([TabletResult("Tests", "not_measured")]) is None
    verdict = run(_write(tmp_path, {"README.txt": "no code\n"}))
    assert (verdict.score, verdict.grade) == (None, None)
    assert verdict.to_dict()["score"] is None


def test_every_commandment_weighs_through_its_tablet_only(tmp_path):
    # Disabling a Commandment that flags nothing leaves the Score where it was;
    # disabling every Commandment of a Tablet takes that Tablet out of the mean.
    root = _write(tmp_path, {"pkg/a.py": LONG + "\n\n" + SHORT})
    base = run(root)
    assert run(root, Config(disabled={18})).score == base.score
    without = run(root, Config(disabled=set(tablet_of(11).commandments)))
    assert "Complexity" not in [t.name for t in without.tablets]
    others = [t.score for t in base.tablets if t.name != "Complexity" and t.status == "measured"]
    assert without.score == pytest.approx(sum(others) / len(others))


def test_the_verdict_is_schema_2(fixtures_dir):
    payload = json.loads(json.dumps(run(fixtures_dir / "bad_example").to_dict()))
    assert list(payload) == [
        "schema_version", "score", "strict_score", "grade", "tablets", "commandments", "violations",
        "suppressions", "hotspots", "skipped_files", "overview", "meta",
    ]
    assert payload["schema_version"] == 2
    assert "v3" not in payload
    assert "weight" not in json.dumps(payload)
    assert [t["name"] for t in payload["tablets"]] == [t.name for t in TABLETS]
    row = payload["tablets"][0]["commandments"][0]
    assert set(row) == {
        "number", "name", "status", "flagged_share", "score", "violation_count", "suppressed_count"
    }
    assert set(payload["tablets"][0]) == {
        "name", "status", "flagged_share", "score", "strict_score", "population", "commandments"
    }
    assert all(v["fingerprint"] for v in payload["violations"])
    assert payload["meta"]["benchmark"]["repositories"] > 0
    assert payload["meta"]["benchmark"]["signature"]


def test_the_flat_commandment_list_is_the_tablet_rows(fixtures_dir):
    verdict = run(fixtures_dir / "bad_example")
    flat = verdict.to_dict()["commandments"]
    assert [c["number"] for c in flat] == sorted(c["number"] for c in flat)
    rows = {(t.name, row["number"]): row for t in verdict.tablets for row in t.commandments}
    assert len(flat) == len(rows)
    for c in flat:
        assert {k: v for k, v in c.items() if k != "tablet"} == rows[(c["tablet"], c["number"])]
        assert tablet_of(c["number"]).name == c["tablet"]


def test_every_violation_is_kept_untruncated(tmp_path):
    # Truncation happens only when rendering.
    source = "".join(f"def f{i}(a, b, c, d, e):\n    return a\n\n\n" for i in range(80))
    verdict = run(_write(tmp_path, {"pkg/a.py": source}))
    assert len([v for v in verdict.violations if v.commandment == 13]) == 80
    assert len(verdict.to_dict()["violations"]) == len(verdict.violations)


def test_hotspots_rank_files_by_their_part_of_the_tablet_shares(tmp_path):
    root = _write(tmp_path, {"pkg/long.py": LONG, "pkg/short.py": SHORT, "pkg/__init__.py": ""})
    verdict = run(root)
    files = [h["file"] for h in verdict.hotspots]
    assert files[0] == "pkg/long.py"
    assert "pkg/short.py" not in files or files.index("pkg/short.py") > 0
    (complexity,) = [t for t in verdict.tablets if t.name == "Complexity"]
    # The parts of a Tablet's share sum to the share.
    assert sum(complexity.file_shares.values()) == pytest.approx(complexity.flagged_share)
    top = verdict.hotspots[0]
    assert top["tablets"]["Complexity"] == pytest.approx(complexity.flagged_share, abs=1e-4)
    assert top["commandment_hits"][11] == 1


def test_a_hotspot_contribution_is_the_mean_of_its_parts():
    tablets = [
        TabletResult("Complexity", "measured", 0.6, 30.0, file_shares={"a.py": 0.6}),
        TabletResult("Clarity", "measured", 0.4, 50.0, file_shares={"a.py": 0.1, "b.py": 0.3}),
        TabletResult("Tests", "not_measured", file_shares={"c.py": 1.0}),
    ]
    found = [Violation(11, "over_length", "a.py", 1, 9), Violation(25, "magic_number", "b.py", 2, 2)]
    ranked = hotspots(tablets, found)
    assert [(h["file"], h["contribution"]) for h in ranked] == [("a.py", 0.35), ("b.py", 0.15)]
    assert ranked[0]["tablets"] == {"Complexity": 0.6, "Clarity": 0.1}
    assert ranked[1]["commandment_hits"] == {25: 1}


def test_files_that_cannot_be_read_or_parsed_are_listed(tmp_path):
    root = _write(tmp_path, {"pkg/a.py": SHORT, "pkg/broken.py": "def oops(:\n"})
    (root / "pkg" / "latin.py").write_bytes(b"NAME = '\xe9'\n")
    verdict = run(root)
    assert verdict.skipped_files == [
        {"file": "pkg/broken.py", "reason": "syntax_error"},
        {"file": "pkg/latin.py", "reason": "not UTF-8"},
    ]


def test_meta_and_overview_present(fixtures_dir):
    verdict = run(fixtures_dir / "good_example")
    assert verdict.overview["file_count"] >= 1
    assert verdict.meta["tool_version"]
    assert "platform" in verdict.meta


def test_mutation_runs_only_with_deep():
    assert Config().is_enabled(20) is False
    assert Config(deep=True).is_enabled(20) is True
    assert Config(deep=True, disabled={20}).is_enabled(20) is False


def test_every_other_commandment_runs_unless_disabled():
    from moses.commandments import ALL_COMMANDMENTS

    config = Config()
    assert [c.number for c in ALL_COMMANDMENTS if not config.is_enabled(c.number)] == [20]
    assert not Config(disabled={4}).is_enabled(4)


def test_a_rule_without_its_rule_config_falls_back_to_the_defaults(tmp_path):
    from moses.config import CommandmentsConfig

    cfg = Config()
    cfg.commandments = CommandmentsConfig(configs={})
    verdict = run(_write(tmp_path, {"pkg/a.py": LONG}), cfg)
    assert verdict.commandments[0]["status"] == "measured"
    assert [c["number"] for c in verdict.commandments if c["status"] == "error"] == []


def test_grade_thresholds():
    assert grade_for(80) == "A"
    assert grade_for(79.9) == "B"
    assert grade_for(65) == "B"
    assert grade_for(50) == "C"
    assert grade_for(35) == "D"
    assert grade_for(20) == "E"
    assert grade_for(19.9) == "F"
