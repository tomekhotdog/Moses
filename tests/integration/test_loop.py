"""Loop integration: init -> status -> check, plus check_invariants record/validate."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from moses.loop_runner import LoopError, default_worktree_path, loop_check, loop_init, loop_status


def _git(args, cwd):
    subprocess.run(["git", *args], cwd=str(cwd), check=True, capture_output=True)


@pytest.fixture
def temp_repo(tmp_path) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(["init", "-q"], repo)
    _git(["config", "user.email", "t@t.co"], repo)
    _git(["config", "user.name", "tester"], repo)
    src = repo / "src"
    src.mkdir()
    (src / "m.py").write_text("def f(a, b, c, d, e):\n    return a\n", encoding="utf-8")
    _git(["add", "-A"], repo)
    _git(["commit", "-qm", "init"], repo)
    return repo


def test_loop_init_in_place(temp_repo):
    summary = loop_init(target=temp_repo, in_place=True, target_path="src/")
    assert "Initialised Moses loop" in summary

    state = temp_repo / ".moses"
    assert (state / "campaign.json").exists()
    assert (state / "ralph.sh").exists()
    assert (state / "check_invariants.py").exists()
    assert (state / "prompt.md").exists()

    campaign = json.loads((state / "campaign.json").read_text())
    assert campaign["schema_version"] == 1
    assert "baseline" in campaign
    assert campaign["iterations"] == []


def test_loop_status_and_check(temp_repo):
    loop_init(target=temp_repo, in_place=True, target_path="src/")
    status = loop_status(worktree=temp_repo)
    assert "Moses loop" in status
    assert "baseline" in status
    assert loop_check(worktree=temp_repo) == 0


def test_check_invariants_record_then_validate(temp_repo):
    loop_init(target=temp_repo, in_place=True, target_path="src/")
    state = temp_repo / ".moses"
    campaign_path = state / "campaign.json"
    checker = state / "check_invariants.py"
    commit = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=str(temp_repo), capture_output=True, text=True
    ).stdout.strip()

    base_score = json.loads(campaign_path.read_text())["baseline"]["score"]

    rec = subprocess.run(
        [
            sys.executable, str(checker), "record",
            "--campaign", str(campaign_path),
            "--iteration", "1",
            "--commit", commit,
            "--score-before", str(base_score),
            "--score-after", str(base_score + 5),
            "--violations-before", "3",
            "--violations-after", "1",
            "--grade-after", "B",
        ],
        capture_output=True, text=True,
    )
    assert rec.returncode == 0, rec.stderr

    campaign = json.loads(campaign_path.read_text())
    assert len(campaign["iterations"]) == 1
    assert campaign["best"]["score"] == base_score + 5

    val = subprocess.run(
        [sys.executable, str(checker), "validate",
         "--campaign", str(campaign_path), "--repo", str(temp_repo)],
        capture_output=True, text=True,
    )
    assert val.returncode == 0, val.stderr


def test_loop_check_flags_shrinking_measured_rules(temp_repo):
    # Mirror of the check_invariants measured-set invariant: loop_check
    # (moses.loop_runner._validate_campaign) must flag it identically.
    loop_init(target=temp_repo, in_place=True, target_path="src/")
    state = temp_repo / ".moses"
    campaign_path = state / "campaign.json"
    campaign = json.loads(campaign_path.read_text())
    base_score = campaign["baseline"]["score"]
    commit = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=str(temp_repo), capture_output=True, text=True
    ).stdout.strip()
    campaign["iterations"] = [
        {"iteration": 1, "commit": commit, "score_before": base_score,
         "score_after": base_score + 5, "measured_rules": [3, 5]},
        {"iteration": 2, "commit": commit, "score_before": base_score + 5,
         "score_after": base_score + 10, "measured_rules": [3]},
    ]
    campaign_path.write_text(json.dumps(campaign), encoding="utf-8")

    from moses.loop_runner import _resolve_state, _validate_campaign

    problems = list(_validate_campaign(campaign, _resolve_state(temp_repo, ".moses")))
    assert any("measured" in p for p in problems)
    assert loop_check(worktree=temp_repo) == 1


def test_check_invariants_detects_bad_commit(temp_repo):
    loop_init(target=temp_repo, in_place=True, target_path="src/")
    state = temp_repo / ".moses"
    campaign_path = state / "campaign.json"
    campaign = json.loads(campaign_path.read_text())
    base_score = campaign["baseline"]["score"]
    campaign["iterations"].append(
        {
            "iteration": 1,
            "commit": "deadbeef" * 5,  # not a real commit
            "score_before": base_score,
            "score_after": base_score + 1,
            "violations_before": 3,
            "violations_after": 3,
            "grade_after": "B",
            "regression": False,
        }
    )
    campaign_path.write_text(json.dumps(campaign), encoding="utf-8")
    # The bogus commit must make validation fail.
    assert loop_check(worktree=temp_repo) == 1


def test_state_dir_is_hidden_when_the_target_is_a_subdirectory(temp_repo):
    # A service inside a monorepo: the state dir is not at the repository root,
    # and the harness's `git clean -fd` must still leave the ledger alone.
    loop_init(target=temp_repo / "src", in_place=True, target_path=".")
    status = subprocess.run(
        ["git", "status", "--porcelain"], cwd=temp_repo, check=True, capture_output=True, text=True
    )
    assert status.stdout == ""
    assert (temp_repo / "src" / ".moses" / "campaign.json").exists()


def test_state_dir_is_hidden_under_a_path_git_would_read_as_a_pattern(temp_repo):
    # Exclude entries are glob patterns: `pkg[1]` unescaped matches `pkg1`.
    package = temp_repo / "pkg[1]"
    package.mkdir()
    (package / "m.py").write_text("def f():\n    return 1\n", encoding="utf-8")
    _git(["add", "-A"], temp_repo)
    _git(["commit", "-qm", "pkg"], temp_repo)
    loop_init(target=package, in_place=True, target_path=".")
    status = subprocess.run(
        ["git", "status", "--porcelain"], cwd=temp_repo, check=True, capture_output=True, text=True
    )
    assert status.stdout == ""


def test_initialising_twice_excludes_the_state_dir_once(temp_repo):
    exclude = temp_repo / ".git" / "info" / "exclude"
    exclude.parent.mkdir(exist_ok=True)
    exclude.write_text("*.log", encoding="utf-8")  # no trailing newline
    loop_init(target=temp_repo, in_place=True, target_path="src/")
    loop_init(target=temp_repo, in_place=True, target_path="src/")
    assert exclude.read_text(encoding="utf-8") == "*.log\n/.moses/\n"


def test_in_place_refuses_a_dirty_tree(temp_repo):
    # A rejected Iteration runs `git reset --hard` and `git clean -fd`; on a
    # dirty tree that would destroy the developer's uncommitted work.
    (temp_repo / "wip.py").write_text("x = 1\n", encoding="utf-8")
    with pytest.raises(LoopError, match="clean working tree"):
        loop_init(target=temp_repo, in_place=True, target_path="src/")
    assert not (temp_repo / ".moses").exists()
    exclude = temp_repo / ".git" / "info" / "exclude"
    assert not exclude.exists() or ".moses" not in exclude.read_text(encoding="utf-8")


def test_cli_reports_a_loop_error_in_one_line(temp_repo):
    # A refusal is an expected outcome for the person at the terminal, not a
    # crash: they should read the reason, not a traceback.
    from click.testing import CliRunner

    from moses import cli

    (temp_repo / "wip.py").write_text("x = 1\n", encoding="utf-8")
    refused = CliRunner().invoke(cli.main, ["loop", "init", str(temp_repo), "--in-place"])
    assert refused.exit_code == 1
    assert "Error: --in-place needs a clean working tree" in refused.output

    missing = CliRunner().invoke(cli.main, ["loop", "status", "--worktree", str(temp_repo)])
    assert missing.exit_code == 1
    assert missing.output.startswith("Error: ")


@pytest.fixture
def repo_without_python(tmp_path) -> Path:
    repo = tmp_path / "docs-only"
    repo.mkdir()
    _git(["init", "-q"], repo)
    _git(["config", "user.email", "t@t.co"], repo)
    _git(["config", "user.name", "tester"], repo)
    (repo / "README.md").write_text("# nothing to judge\n", encoding="utf-8")
    _git(["add", "-A"], repo)
    _git(["commit", "-qm", "init"], repo)
    return repo


def test_init_refuses_a_baseline_with_nothing_measured_in_place(repo_without_python):
    # A baseline without a Score rejects every Iteration and leaves nothing
    # to beat: the campaign must not start, nor leave a ledger behind.
    with pytest.raises(LoopError, match="nothing measured"):
        loop_init(target=repo_without_python, in_place=True, target_path="src/")
    assert not (repo_without_python / ".moses" / "campaign.json").exists()


def test_init_refuses_a_baseline_with_nothing_measured_and_removes_its_worktree(repo_without_python):
    with pytest.raises(LoopError, match="nothing measured"):
        loop_init(target=repo_without_python, target_path="src/")
    assert not default_worktree_path(repo_without_python).exists()
    assert "moses/loop" not in subprocess.run(
        ["git", "branch", "--list"], cwd=repo_without_python, capture_output=True, text=True
    ).stdout


def test_worktree_mode_refuses_a_subdirectory_target(temp_repo):
    # A worktree is of the whole repository: the campaign would judge the
    # repository's `src/`, not the subdirectory's, and say nothing about it.
    sub = temp_repo / "pkg"
    sub.mkdir()
    with pytest.raises(LoopError, match="repository root"):
        loop_init(target=sub, target_path="src/")
    assert not (temp_repo / "pkg-moses-loop").exists()
    assert "moses/loop" not in subprocess.run(
        ["git", "branch", "--list"], cwd=temp_repo, capture_output=True, text=True
    ).stdout
