"""The autonomous improvement loop (RALPH harness) driver.

Responsibilities, kept deliberately thin so the heavy lifting lives in the shell
harness (``ralph.sh``) and the invariant checker (``check_invariants.py``):

- ``loop_init``  — prepare a working area (a git worktree, or the repo in place),
  drop the loop template (prompt.md, ralph.sh, check_invariants.py) and a seed
  ``campaign.json`` into ``<state-dir>/``, and record the baseline Verdict.
- ``loop_run``   — execute ``ralph.sh`` for up to N iterations / H hours.
- ``loop_check`` — validate ``campaign.json`` against git history and the live
  Verdict (delegates to ``check_invariants.py``).
- ``loop_status``— print a terse one-screen progress summary.

The campaign audit trail (``campaign.json``) is the single source of truth: every
iteration appends a record with the commit, the Score before/after, and the
violation delta. Nothing here calls an LLM directly — that is the harness's job.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from importlib import resources
from itertools import accumulate, chain
from pathlib import Path

from .config import Config, ConfigError
from .engine import run as engine_run
from .models import grade_for

TEMPLATE_PACKAGE = "moses.loop_template"
TEMPLATE_FILES = ("prompt.md", "ralph.sh", "check_invariants.py")
CAMPAIGN_FILE = "campaign.json"
SCHEMA_VERSION = 1
CAMPAIGN_INDENT = 2
EXECUTABLE_MODE = 0o755  # the harness and the checker run as scripts
# The audit trail records a Score to two decimals: two Scores closer than a
# hundredth are the same Score.
SCORE_DECIMALS = 2
SCORE_TOLERANCE = 0.01


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _git(args: list[str], cwd: Path) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", *args],
        cwd=str(cwd),
        capture_output=True,
        text=True,
    )


def _git_ok(args: list[str], cwd: Path) -> str:
    proc = _git(args, cwd)
    if proc.returncode != 0:
        raise LoopError(f"git {' '.join(args)} failed: {proc.stderr.strip()}")
    return proc.stdout.strip()


def _is_git_repo(path: Path) -> bool:
    return _git(["rev-parse", "--is-inside-work-tree"], path).returncode == 0


def _head_commit(path: Path) -> str | None:
    proc = _git(["rev-parse", "HEAD"], path)
    return proc.stdout.strip() if proc.returncode == 0 else None


def _copy_template(state_dir: Path) -> None:
    """Copy the loop template files into the campaign state directory."""
    state_dir.mkdir(parents=True, exist_ok=True)
    pkg = resources.files(TEMPLATE_PACKAGE)
    for name in TEMPLATE_FILES:
        src = pkg / name
        dst = state_dir / name
        dst.write_text(src.read_text(encoding="utf-8"), encoding="utf-8")
        if name.endswith((".sh", ".py")):
            dst.chmod(EXECUTABLE_MODE)


def _exclude_state_dir(worktree: Path, state_dir_name: str) -> None:
    """Hide the state dir from git, so the harness's own ``git clean -fd`` and
    ``git add -A`` can neither delete nor commit the campaign ledger.

    The entry goes in the repository's ``info/exclude``: it touches no tracked
    file, applies to every worktree of the repository, and is left in place.
    """
    # Exclude entries are glob patterns anchored at the repository root, which
    # is not the worktree when the target is a subdirectory of a larger repo.
    prefix = _git_ok(["rev-parse", "--show-prefix"], worktree)
    literal = re.sub(r"([\\\[*?])", r"\\\1", f"{prefix}{state_dir_name}")
    entry = f"/{literal}/"
    # git gives the path relative to the worktree, or absolute (a linked
    # worktree's lives in the main repository): joining keeps an absolute one.
    exclude = worktree / _git_ok(["rev-parse", "--git-path", "info/exclude"], worktree)
    try:
        existing = exclude.read_text(encoding="utf-8") if exclude.exists() else ""
        if entry in existing.splitlines():
            return
        exclude.parent.mkdir(parents=True, exist_ok=True)
        separator = "" if not existing or existing.endswith("\n") else "\n"
        exclude.write_text(f"{existing}{separator}{entry}\n", encoding="utf-8")
    except OSError as error:
        raise LoopError(f"cannot hide {state_dir_name}/ from git: {error}") from error


def _seed_state_dir(worktree: Path, state_dir_name: str, campaign: dict) -> Path:
    """Lay down the state dir, hidden from git: the loop template and the
    seed ``campaign.json``. Returns the state dir."""
    state_dir = worktree / state_dir_name
    _exclude_state_dir(worktree, state_dir_name)
    _copy_template(state_dir)
    campaign_text = json.dumps(campaign, indent=CAMPAIGN_INDENT) + "\n"
    (state_dir / CAMPAIGN_FILE).write_text(campaign_text, encoding="utf-8")
    return state_dir


def _score_of(target: Path, target_path: str, deep: bool = False) -> dict:
    """Return a small Verdict snapshot for the audit trail. Its ``score`` and
    ``grade`` are the strict Score's, as everywhere in the Loop: a
    Suppression must not lift the Score a campaign starts from."""
    requested = target / target_path if target_path else target
    judged = requested if requested.exists() else target
    try:
        config = Config.discover(judged)
    except ConfigError as error:
        raise LoopError(str(error)) from error
    verdict = engine_run(judged, config.with_overrides(deep=deep))
    strict = verdict.strict_score
    score, grade = (None, None) if strict is None else (round(strict, SCORE_DECIMALS), grade_for(strict))
    measured = [c for c in verdict.commandments if c["status"] == "measured"]
    return {
        "score": score,
        "grade": grade,
        "violations": sum(c["violation_count"] for c in measured),
        "commandments": {str(c["number"]): c["score"] for c in measured},
        "commit": _head_commit(target),
        "timestamp": _now(),
    }


class LoopError(RuntimeError):
    """Raised for recoverable loop set-up / validation problems."""


@dataclass
class CampaignPaths:
    target: Path
    worktree: Path
    state_dir: Path
    campaign: Path


def default_worktree_path(target: str | Path) -> Path:
    """The default sibling worktree dir for a target repo."""
    target = Path(target).resolve()
    return target.parent / f"{target.name}-moses-loop"


def _resolve_state(worktree: str | Path, state_dir_name: str) -> CampaignPaths:
    wt = Path(worktree).resolve()
    state = wt / state_dir_name
    return CampaignPaths(
        target=wt,
        worktree=wt,
        state_dir=state,
        campaign=state / CAMPAIGN_FILE,
    )


def _load_campaign(campaign_path: Path) -> dict:
    if not campaign_path.exists():
        raise LoopError(f"no campaign at {campaign_path}; run `moses loop init` first")
    return json.loads(campaign_path.read_text(encoding="utf-8"))


# --------------------------------------------------------------------------- #
# init
# --------------------------------------------------------------------------- #


def _require_clean_tree(target: Path) -> None:
    if _git_ok(["status", "--porcelain"], target):
        raise LoopError(
            "--in-place needs a clean working tree: a rejected iteration runs "
            "`git reset --hard` and `git clean -fd`. Commit or stash first."
        )


def _require_repository_root(target: Path, target_path: str) -> None:
    prefix = _git_ok(["rev-parse", "--show-prefix"], target)
    if prefix:
        raise LoopError(
            f"{target} is inside a repository, not its root. A worktree holds the "
            f"whole repository: run from the repository root with "
            f"--target-path {prefix}{target_path}, or use --in-place here."
        )


def _unused_worktree_dir(target: Path, worktree_path: str | None) -> Path:
    """Where the campaign's worktree goes: ``worktree_path``, or beside ``target``."""
    worktree = Path(worktree_path).resolve() if worktree_path else default_worktree_path(target)
    if worktree.exists():
        raise LoopError(f"worktree path already exists: {worktree}")
    return worktree


def loop_init(
    *,
    target: str | Path,
    branch: str | None = None,
    worktree_path: str | None = None,
    base_ref: str = "HEAD",
    target_path: str = "src/",
    state_dir_name: str = ".moses",
    in_place: bool = False,
) -> str:
    """Prepare a campaign and return a human-readable summary.

    In ``in_place`` mode the loop commits onto the current branch of ``target``.
    Otherwise a dedicated git worktree is created (isolated branch) so the loop
    never touches the user's working tree.
    """
    target = Path(target).resolve()
    if not _is_git_repo(target):
        raise LoopError(f"{target} is not a git repository")

    if in_place:
        _require_clean_tree(target)
        worktree = target
    else:
        _require_repository_root(target, target_path)
        branch = branch or f"moses/loop-{datetime.now().strftime('%Y%m%d-%H%M%S')}"
        worktree = _unused_worktree_dir(target, worktree_path)
        _git_ok(["worktree", "add", "-b", branch, str(worktree), base_ref], target)

    baseline = _score_of(worktree, target_path)
    if baseline["score"] is None:
        # No Score to beat: every Iteration would be rejected. Leave nothing behind.
        if not in_place:
            _git_ok(["worktree", "remove", "--force", str(worktree)], target)
            _git_ok(["branch", "-D", branch], target)
        raise LoopError(
            f"nothing measured in {target_path or 'the tree'} at {base_ref}: the "
            f"baseline has no Score to improve. Point --target-path at Python source."
        )

    state_dir = _seed_state_dir(
        worktree,
        state_dir_name,
        {
            "schema_version": SCHEMA_VERSION,
            "created": _now(),
            "target_path": target_path,
            "in_place": in_place,
            "branch": branch,
            "base_ref": base_ref,
            "baseline": baseline,
            "best": baseline,
            "iterations": [],
        },
    )

    mode = "in-place" if in_place else f"worktree ({branch})"
    return (
        f"Initialised Moses loop [{mode}]\n"
        f"  worktree:   {worktree}\n"
        f"  state dir:  {state_dir}\n"
        f"  judging:    {target_path}\n"
        f"  baseline:   {baseline['score']} ({baseline['grade']}), "
        f"{baseline['violations']} violations\n"
        f"\nNext: moses loop run --worktree {worktree}"
    )


# --------------------------------------------------------------------------- #
# run
# --------------------------------------------------------------------------- #


def _ralph_path(paths: CampaignPaths) -> Path:
    ralph = paths.state_dir / "ralph.sh"
    if not ralph.exists():
        raise LoopError(f"missing harness: {ralph}; re-run `moses loop init`")
    return ralph


def _loop_env(
    paths: CampaignPaths,
    engine: str,
    max_iterations: int,
    max_hours: float,
    cooldown: int,
) -> dict[str, str]:
    env = dict(os.environ)
    # The coding engine is told to run `moses …`: make the console script that
    # sits beside this interpreter resolvable when PATH lacks one. Appended, so
    # the target project's own `python` and `pytest` are never shadowed.
    own_bin = str(Path(sys.executable).parent)
    env["PATH"] = os.pathsep.join(filter(None, [env.get("PATH"), own_bin]))
    env.update(
        {
            "MOSES_WORKTREE": str(paths.worktree),
            "MOSES_STATE_DIR": str(paths.state_dir),
            "MOSES_ENGINE": engine,
            "MOSES_MAX_ITERATIONS": str(max_iterations),
            "MOSES_MAX_HOURS": str(max_hours),
            "MOSES_COOLDOWN": str(cooldown),
            "MOSES_PYTHON": sys.executable,
        }
    )
    return env


def loop_run(
    *,
    worktree: str | Path,
    state_dir_name: str = ".moses",
    engine: str = "auto",
    max_iterations: int = 10,
    max_hours: float = 0.0,
    cooldown: int = 5,
) -> int:
    """Execute the RALPH harness (blocking). Returns the harness exit code."""
    paths = _resolve_state(worktree, state_dir_name)
    _load_campaign(paths.campaign)  # fail fast if not initialised
    ralph = _ralph_path(paths)
    env = _loop_env(paths, engine, max_iterations, max_hours, cooldown)
    proc = subprocess.run(["bash", str(ralph)], cwd=str(paths.worktree), env=env)
    return proc.returncode


def loop_spawn(
    *,
    worktree: str | Path,
    state_dir_name: str = ".moses",
    engine: str = "auto",
    max_iterations: int = 10,
    max_hours: float = 0.0,
    cooldown: int = 5,
) -> subprocess.Popen[bytes]:
    """Start the RALPH harness as a *detached* background process (non-blocking).

    ``start_new_session=True`` puts the harness in its own session/process group,
    detached from the controlling terminal: it survives the launcher (the
    dashboard) exiting — quitting the UI detaches, it does not stop the campaign.
    When the launcher exits, the harness is reparented to init and reaped there
    (no zombie). Use ``loop_stop`` (which signals the whole process group) to end
    a detached run. The returned pid is the group leader.

    stdin/stdout/stderr are all redirected to ``DEVNULL``: the harness writes its
    own loop.log, and detaching stdin keeps it from competing with the dashboard
    for the terminal.
    """
    paths = _resolve_state(worktree, state_dir_name)
    _load_campaign(paths.campaign)
    ralph = _ralph_path(paths)
    env = _loop_env(paths, engine, max_iterations, max_hours, cooldown)
    return subprocess.Popen(
        ["bash", str(ralph)],
        cwd=str(paths.worktree),
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )


# --------------------------------------------------------------------------- #
# detached-harness lifecycle: pidfile + stop
# --------------------------------------------------------------------------- #

PIDFILE = "harness.pid"
# A stopped harness gets ~2s, STOP_POLLS checks STOP_POLL_SECONDS apart, to
# exit on SIGTERM before its process group is killed.
STOP_POLLS = 20
STOP_POLL_SECONDS = 0.1


def write_pidfile(paths: CampaignPaths, pid: int) -> None:
    (paths.state_dir / PIDFILE).write_text(str(pid), encoding="utf-8")


def read_pidfile(paths: CampaignPaths) -> int | None:
    try:
        return int((paths.state_dir / PIDFILE).read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return None


def _pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


def harness_running(paths: CampaignPaths) -> bool:
    """True if a detached harness recorded in the pidfile is still alive."""
    pid = read_pidfile(paths)
    return pid is not None and _pid_alive(pid)


def _signal_group(pid: int, signum: int) -> None:
    """Send ``signum`` to the process group ``pid`` leads, which may have
    exited meanwhile: then there is nothing left to signal."""
    try:
        os.killpg(pid, signum)
    except OSError:
        pass


def _stop_group(pid: int) -> None:
    """SIGTERM the process group ``pid`` leads; SIGKILL it if it outlives the grace period."""
    import signal
    import time

    _signal_group(pid, signal.SIGTERM)
    for _ in range(STOP_POLLS):
        if not _pid_alive(pid):
            break
        time.sleep(STOP_POLL_SECONDS)
    if _pid_alive(pid):
        _signal_group(pid, signal.SIGKILL)


def loop_stop(*, worktree: str | Path, state_dir_name: str = ".moses") -> str:
    """Terminate a detached harness (its whole process group) and clear the pidfile."""
    paths = _resolve_state(worktree, state_dir_name)
    pid = read_pidfile(paths)
    running = pid is not None and _pid_alive(pid)
    if running:
        _stop_group(pid)
    (paths.state_dir / PIDFILE).unlink(missing_ok=True)
    return f"stopped campaign (pid {pid})" if running else "no running campaign"


# --------------------------------------------------------------------------- #
# check
# --------------------------------------------------------------------------- #


def loop_check(*, worktree: str | Path, state_dir_name: str = ".moses") -> int:
    """Validate the campaign audit trail. Returns 0 if valid, 1 otherwise."""
    paths = _resolve_state(worktree, state_dir_name)
    campaign = _load_campaign(paths.campaign)

    problems = list(_validate_campaign(campaign, paths))
    if problems:
        for p in problems:
            print(f"FAIL: {p}", file=sys.stderr)
        return 1
    print(f"OK: campaign valid — {len(campaign.get('iterations', []))} iteration(s)")
    return 0


def _validate_campaign(campaign: dict, paths: CampaignPaths):
    """Yield human-readable problem strings; empty means valid."""
    if campaign.get("schema_version") != SCHEMA_VERSION:
        yield f"schema_version {campaign.get('schema_version')} != {SCHEMA_VERSION}"

    baseline = campaign.get("baseline") or {}
    if "score" not in baseline:
        yield "baseline.score missing"

    iterations = campaign.get("iterations", [])
    yield from _iteration_problems(iterations, baseline.get("score"), paths.target)
    yield from _best_problems(campaign.get("best") or {}, iterations, baseline.get("score", 0))


def _iteration_problems(iterations: list[dict], baseline_score: float | None, repo: Path):
    """Each Iteration record's problems, in record order, labelled with its
    number. An Iteration starts from the Score the one before it ended on
    (the baseline's, for the first) and from the last measured set recorded,
    empty before the first: records without one (older campaigns) are
    tolerated and don't change it."""
    prior_scores = accumulate(
        iterations, lambda prior, record: record.get("score_after", prior), initial=baseline_score
    )
    prior_sets = accumulate(
        iterations,
        lambda prior, record: set(record["measured_rules"]) if "measured_rules" in record else prior,
        initial=frozenset(),
    )
    for i, (record, prior_score, prior_set) in enumerate(zip(iterations, prior_scores, prior_sets)):
        label = record.get("iteration", i)
        for problem in chain(_record_problems(record, repo), _step_problems(record, prior_score, prior_set)):
            yield f"iteration {label}: {problem}"


def _record_problems(record: dict, repo: Path):
    """What an Iteration record lacks: a required key, or its commit in ``repo``."""
    for key in ("commit", "score_before", "score_after"):
        if key not in record:
            yield f"missing '{key}'"
    commit = record.get("commit")
    if commit and _git(["cat-file", "-e", f"{commit}^{{commit}}"], repo).returncode != 0:
        yield f"commit {commit[:8]} not found in repo"


def _step_problems(record: dict, prior_score: float | None, prior_set: frozenset | set):
    """How an Iteration breaks the campaign's invariants against the one before it."""
    # Score continuity: score_before is the prior iteration's score_after.
    before = record.get("score_before")
    if prior_score is not None and before is not None and abs(before - prior_score) > SCORE_TOLERANCE:
        yield f"score_before {before} != prior score_after {prior_score}"
    # Violations must never silently increase without a recorded regression flag.
    vb, va = record.get("violations_before"), record.get("violations_after")
    if vb is not None and va is not None and va > vb and not record.get("regression"):
        yield f"violations rose {vb}->{va} without regression flag"
    # The measured set must never shrink. Mirrors the same check in
    # loop_template/check_invariants.py. The baseline snapshot has no
    # measured set, so baseline -> iteration 1 is only enforced live by
    # `accept`, not by this post-hoc audit.
    if "measured_rules" in record:
        dropped = prior_set - set(record["measured_rules"])
        if dropped:
            yield f"measured set shrank vs prior ({sorted(dropped)})"


def _best_problems(best: dict, iterations: list[dict], baseline_score: float | None):
    """Whether ``best`` falls short of a Score the campaign reached."""
    if iterations and "score" in best:
        max_after = max(
            (record.get("score_after", baseline_score) for record in iterations),
            default=baseline_score,
        )
        if best["score"] < max(max_after, baseline_score) - SCORE_TOLERANCE:
            yield f"best.score {best['score']} lower than an observed score"


# --------------------------------------------------------------------------- #
# status
# --------------------------------------------------------------------------- #


def loop_status(*, worktree: str | Path, state_dir_name: str = ".moses") -> str:
    """Return a terse progress summary string."""
    paths = _resolve_state(worktree, state_dir_name)
    campaign = _load_campaign(paths.campaign)

    baseline = campaign.get("baseline", {})
    best = campaign.get("best", {})
    iterations = campaign.get("iterations", [])
    last = iterations[-1] if iterations else None

    lines = [
        f"Moses loop @ {paths.worktree}",
        f"  branch:     {campaign.get('branch') or '(in-place)'}",
        f"  baseline:   {baseline.get('score')} ({baseline.get('grade')}), "
        f"{baseline.get('violations')} violations",
        f"  best:       {best.get('score')} ({best.get('grade')})",
        f"  iterations: {len(iterations)}",
    ]
    if last:
        lines.append(
            f"  last:       #{last.get('iteration')} "
            f"{last.get('score_before')} -> {last.get('score_after')}{_score_change(last)}"
        )
    return "\n".join(lines)


def _score_change(record: dict) -> str:
    """`` (+1.5)``: how far an Iteration moved the Score; empty when it lacks
    either Score."""
    before, after = record.get("score_before"), record.get("score_after")
    if before is None or after is None:
        return ""
    delta = round(after - before, SCORE_DECIMALS)
    sign = "+" if delta >= 0 else ""
    return f" ({sign}{delta})"
