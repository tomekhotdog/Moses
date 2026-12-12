"""The RALPH harness (ralph.sh) actually enters its iteration loop.

Regression guard for the bug where a default ``--max-hours 0.0`` was passed to
the harness as the string ``"0.0"`` — the old ``[ "$MAX_HOURS" = "0" ]`` check
missed it, computed a zero budget, and the loop exited "time budget reached"
before iteration 1. Uses ``engine=none`` so no coding engine is required.

Also drives the harness end-to-end through its accept path (dirty tree ->
judge-after -> ``accept`` -> commit -> ``record``) and its reject path (a fake
``claude`` engine injects a regression -> ``accept`` fails -> revert).
"""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

import pytest

from moses.loop_runner import loop_init, loop_run


def _git_out(args: list[str], repo: Path) -> str:
    return subprocess.run(
        ["git", *args], cwd=repo, capture_output=True, text=True, check=True
    ).stdout


@pytest.fixture
def inited_repo(tmp_path):
    repo = tmp_path / "proj"
    (repo / "src").mkdir(parents=True)
    (repo / "src" / "m.py").write_text("def add(a, b):\n    return a + b\n", encoding="utf-8")
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
    # Local identity so ralph.sh's own `git commit` works hermetically.
    subprocess.run(["git", "config", "user.email", "t@t"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.name", "t"], cwd=repo, check=True)
    subprocess.run(["git", "add", "-A"], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-qm", "init"], cwd=repo, check=True)
    loop_init(target=repo, target_path="src/", in_place=True)
    return repo


def test_harness_enters_loop_with_default_unlimited_hours(inited_repo):
    # max_hours=0.0 means "unlimited": the harness must run the iteration, not
    # exit at iteration 0 with "time budget reached".
    code = loop_run(
        worktree=inited_repo, engine="none",
        max_iterations=1, max_hours=0.0, cooldown=0,
    )
    log = (Path(inited_repo) / ".moses" / "loop.log").read_text(encoding="utf-8")
    assert "iteration 1/1" in log, log
    assert "time budget reached" not in log, log
    assert code == 0


def test_harness_writes_status_and_baseline_per_rule(inited_repo):
    loop_run(worktree=inited_repo, engine="none",
             max_iterations=1, max_hours=0.0, cooldown=0)
    state = Path(inited_repo) / ".moses"
    status = json.loads((state / "status.json").read_text())
    assert status["phase"] == "done"
    campaign = json.loads((state / "campaign.json").read_text())
    base_rules = campaign["baseline"]["commandments"]
    assert isinstance(base_rules, dict) and base_rules  # per-rule scores captured


def test_accept_path_commits_and_records_iteration(inited_repo):
    # engine=none makes run_engine a no-op, so a change staged *before* the run
    # is what sends the harness down the accept path. The change must live
    # outside the judged target_path (src/): the judge-before runs on the
    # already-dirty tree, and the final `validate` enforces score continuity
    # with the clean-tree baseline, so the edit must be score-neutral.
    (inited_repo / "NOTES.md").write_text("campaign scratch notes\n", encoding="utf-8")
    subprocess.run(["git", "add", "NOTES.md"], cwd=inited_repo, check=True)

    code = loop_run(worktree=inited_repo, engine="none",
                    max_iterations=1, max_hours=0.0, cooldown=0)

    log = (inited_repo / ".moses" / "loop.log").read_text(encoding="utf-8")
    assert code == 0, log
    assert "ACCEPT" in log, log  # the accept subcommand's stdout lands in the log
    campaign = json.loads((inited_repo / ".moses" / "campaign.json").read_text())
    assert len(campaign["iterations"]) == 1
    measured = campaign["iterations"][0]["measured_rules"]
    assert measured and all(isinstance(n, int) for n in measured)
    assert _git_out(["status", "--porcelain"], inited_repo) == ""  # harness committed


def test_reject_path_reverts_and_records_nothing(inited_repo, tmp_path, monkeypatch):
    # A fake `claude` on PATH plays the coding engine. It must swallow arbitrary
    # args (ralph.sh invokes `claude -p "..." --permission-mode acceptEdits`);
    # it injects magic-number assignments into the target, raising C25
    # violations so the judge-after must reject and revert the iteration.
    bindir = tmp_path / "bin"
    bindir.mkdir()
    fake = bindir / "claude"
    fake.write_text(
        "#!/usr/bin/env bash\n"
        "for i in $(seq 1 20); do\n"
        "  printf 'x%s = 1234%s\\n' \"$i\" \"$i\" >> \"${MOSES_WORKTREE}/src/m.py\"\n"
        "done\n",
        encoding="utf-8",
    )
    fake.chmod(0o755)
    monkeypatch.setenv("PATH", f"{bindir}{os.pathsep}{os.environ['PATH']}")
    head_before = _git_out(["rev-parse", "HEAD"], inited_repo).strip()

    code = loop_run(worktree=inited_repo, engine="claude",
                    max_iterations=1, max_hours=0.0, cooldown=0)

    log = (inited_repo / ".moses" / "loop.log").read_text(encoding="utf-8")
    assert code == 0, log
    assert "REJECT" in log, log
    campaign = json.loads((inited_repo / ".moses" / "campaign.json").read_text())
    assert campaign["iterations"] == []  # regressions are never recorded
    assert _git_out(["rev-parse", "HEAD"], inited_repo).strip() == head_before
    assert _git_out(["status", "--porcelain"], inited_repo) == ""  # revert ran


def _repo_with_a_magic_number(tmp_path: Path, line: str) -> Path:
    repo = tmp_path / "proj"
    (repo / "src").mkdir(parents=True)
    (repo / "src" / "m.py").write_text(f"def price(amount):\n{line}\n", encoding="utf-8")
    for args in (["init", "-q"], ["config", "user.email", "t@t"], ["config", "user.name", "t"],
                 ["add", "-A"], ["commit", "-qm", "init"]):
        subprocess.run(["git", *args], cwd=repo, check=True)
    return repo


def test_an_iteration_that_only_adds_a_suppression_is_reverted(tmp_path, monkeypatch):
    # The Loop's gaming test: a fake engine excuses the magic number instead
    # of naming it. The Score would rise; the Loop reads the strict Score and
    # refuses an Iteration that suppresses, so nothing is committed or recorded.
    repo = _repo_with_a_magic_number(tmp_path, "    return amount * 1.17 + 42")
    loop_init(target=repo, target_path="src/", in_place=True)
    bindir = tmp_path / "bin"
    bindir.mkdir()
    fake = bindir / "claude"
    fake.write_text(
        "#!/usr/bin/env bash\n"
        "printf 'def price(amount):\\n    return amount * 1.17 + 42  # moses: ignore[C25]\\n'"
        " > \"${MOSES_WORKTREE}/src/m.py\"\n",
        encoding="utf-8",
    )
    fake.chmod(0o755)
    monkeypatch.setenv("PATH", f"{bindir}{os.pathsep}{os.environ['PATH']}")
    head_before = _git_out(["rev-parse", "HEAD"], repo).strip()

    code = loop_run(worktree=repo, engine="claude", max_iterations=1, max_hours=0.0, cooldown=0)

    log = (repo / ".moses" / "loop.log").read_text(encoding="utf-8")
    assert code == 0, log
    assert "REJECT" in log and "suppress" in log, log
    campaign = json.loads((repo / ".moses" / "campaign.json").read_text())
    assert campaign["iterations"] == []
    assert _git_out(["rev-parse", "HEAD"], repo).strip() == head_before
    assert "moses: ignore" not in (repo / "src" / "m.py").read_text(encoding="utf-8")


def test_the_baseline_is_the_strict_score(tmp_path):
    # A Suppression already in the tree does not lift the Score the Loop
    # starts from: the campaign, its status and its dashboard read the
    # strict Score throughout.
    from moses.engine import run

    repo = _repo_with_a_magic_number(tmp_path, "    return amount * 1.17 + 42  # moses: ignore[C25]")
    verdict = run(repo / "src")
    assert verdict.strict_score < verdict.score
    loop_init(target=repo, target_path="src/", in_place=True)
    baseline = json.loads((repo / ".moses" / "campaign.json").read_text())["baseline"]
    assert baseline["score"] == round(verdict.strict_score, 2)


def test_harness_runs_without_moses_on_path(inited_repo, monkeypatch):
    # A work laptop may have neither `moses` nor a suitable `python3` on PATH.
    # The harness must judge with the interpreter that is running Moses.
    monkeypatch.setenv("PATH", "/usr/bin:/bin")
    code = loop_run(
        worktree=inited_repo, engine="none",
        max_iterations=1, max_hours=0.0, cooldown=0,
    )
    log = (inited_repo / ".moses" / "loop.log").read_text(encoding="utf-8")
    assert "judge produced no verdict" not in log, log
    assert code == 0, log


def test_state_dir_is_invisible_to_git(inited_repo):
    # The harness runs `git clean -fd` on reject and `git add -A` on accept:
    # the campaign ledger must survive the first and never enter the second.
    assert _git_out(["status", "--porcelain"], inited_repo) == ""
    assert (inited_repo / ".moses" / "campaign.json").exists()


def test_a_module_in_the_target_cannot_shadow_what_the_harness_imports(tmp_path):
    # A foreign repository may well have a `json.py` or `types.py` at its root.
    # The harness runs from there; its own Python must not pick those up, or
    # the target's code runs and every judgement comes back empty.
    repo = tmp_path / "proj"
    (repo / "src").mkdir(parents=True)
    (repo / "src" / "m.py").write_text("def add(a, b):\n    return a + b\n", encoding="utf-8")
    (repo / "json.py").write_text("raise SystemExit('target code ran')\n", encoding="utf-8")
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.email", "t@t"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.name", "t"], cwd=repo, check=True)
    subprocess.run(["git", "add", "-A"], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-qm", "init"], cwd=repo, check=True)
    loop_init(target=repo, target_path="src/", in_place=True)

    code = loop_run(worktree=repo, engine="none", max_iterations=1, max_hours=0.0, cooldown=0)

    log = (repo / ".moses" / "loop.log").read_text(encoding="utf-8")
    assert "target code ran" not in log, log
    assert "judge produced no verdict" not in log, log
    assert code == 0, log
    status = json.loads((repo / ".moses" / "status.json").read_text(encoding="utf-8"))
    assert status["phase"] == "done"
