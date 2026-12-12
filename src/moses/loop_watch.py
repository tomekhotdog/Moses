"""Read a Moses loop campaign's live state for display.

A pure reader over the artifacts the RALPH harness writes incrementally
(`campaign.json`, `loop.log`, `verdict.json`/`after.json`, git). Returns an
immutable `CampaignState` snapshot. Tolerant of partial, missing, or mid-append
files — never raises on a malformed read — so a UI polling this while the loop
writes can render safely.
"""

from __future__ import annotations

import json
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

_BLOCKS = "▁▂▃▄▅▆▇█"
# matches "C25", "C4" — the Commandment a commit subject targets
_CMD_RE = re.compile(r"\bC(\d+)\b")


def sparkline(values: list[float]) -> str:
    """ASCII sparkline of a numeric series (shared with the offline reporter)."""
    if not values:
        return ""
    lo, hi = min(values), max(values)
    if hi - lo < 1e-9:
        return _BLOCKS[0] * len(values)
    out = []
    for v in values:
        idx = int((v - lo) / (hi - lo) * (len(_BLOCKS) - 1))
        out.append(_BLOCKS[idx])
    return "".join(out)


@dataclass(frozen=True)
class RuleScore:
    number: int | None
    name: str
    score: float


@dataclass(frozen=True)
class CurrentIteration:
    iteration: int
    max_iterations: int
    phase: str
    before_score: float | None
    before_violations: int | None
    started_at: int | None


@dataclass(frozen=True)
class IterationRow:
    iteration: int
    score_before: float | None
    score_after: float | None
    violations_before: int | None
    violations_after: int | None
    grade_after: str | None
    regression: bool
    commit: str | None
    subject: str
    commandment: str  # "C25" or "—"
    diffstat: str = ""  # ledger-stored stat, used as a no-git fallback (demo mode)


@dataclass(frozen=True)
class CampaignSummary:
    baseline_score: float
    final_score: float
    best_score: float | None
    total_gain: float
    iterations: int
    improving: int
    regressing: int


@dataclass(frozen=True)
class CampaignState:
    exists: bool
    target_path: str
    branch: str | None
    baseline_score: float | None
    baseline_grade: str | None
    best_score: float | None
    best_grade: str | None
    rows: tuple[IterationRow, ...]
    scores: tuple[float, ...]
    weakest_rules: tuple[RuleScore, ...]
    all_rules: tuple[RuleScore, ...]
    baseline_rules: dict[int, float]
    current: "CurrentIteration | None"
    finished: bool
    log_tail: tuple[str, ...]
    last_diffstat: str

    @property
    def sparkline(self) -> str:
        return sparkline(list(self.scores))

    @property
    def total_gain(self) -> float:
        if not self.scores:
            return 0.0
        return round(self.scores[-1] - self.scores[0], 2)

    @property
    def final_score(self) -> float | None:
        return self.scores[-1] if self.scores else self.baseline_score

    @property
    def summary(self) -> CampaignSummary:
        base = self.scores[0] if self.scores else (self.baseline_score or 0.0)
        final = self.scores[-1] if self.scores else base
        deltas = [
            r.score_after - r.score_before
            for r in self.rows
            if r.score_after is not None and r.score_before is not None
        ]
        return CampaignSummary(
            baseline_score=round(base, 2),
            final_score=round(final, 2),
            best_score=self.best_score,
            total_gain=round(final - base, 2),
            iterations=len(self.rows),
            improving=sum(1 for d in deltas if d > 0),
            regressing=sum(1 for d in deltas if d < 0),
        )


def _as_dict(value: object) -> dict:
    """``value`` when it is a JSON object, else an empty one."""
    return value if isinstance(value, dict) else {}


def _read_json(path: Path) -> object | None:
    """The parsed JSON at ``path``; None when it is missing or malformed."""
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _mtime(p: Path) -> float:
    """When ``p`` last changed; a missing file reads as the epoch, older than any real one."""
    try:
        return p.stat().st_mtime
    except OSError:
        return 0.0


def _git(args: list[str], cwd: Path) -> str:
    try:
        proc = subprocess.run(
            ["git", *args], cwd=cwd, capture_output=True, text=True, timeout=5
        )
        return proc.stdout if proc.returncode == 0 else ""
    except (OSError, subprocess.SubprocessError):
        return ""


def _commit_subjects(commits: list[str], worktree: Path) -> dict[str, str]:
    """Map each commit -> its subject line in a single git call.

    Robust to missing commits / no repo: a failed git call yields no subjects,
    and a commit with an empty subject maps to ''.
    """
    if not commits:
        return {}
    out = _git(["log", "--no-walk", "--format=%H%x09%s", *commits], worktree)
    lines = (line.partition("\t") for line in out.splitlines())
    return {h.strip(): subj.strip() for h, _, subj in lines}


def read_log(state_dir: str | Path) -> tuple[str, ...]:
    """The full loop.log as a tuple of lines (empty if absent)."""
    try:
        text = (Path(state_dir) / "loop.log").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ()
    return tuple(text.splitlines())


def _git_show(state_dir: Path, commit: str | None, *options: str) -> str:
    """``git show`` of one iteration's ``commit`` in the campaign worktree (the
    state dir's parent). '' when there is no commit, no repo, or git fails."""
    if not commit:
        return ""
    return _git(["show", *options, commit], state_dir.parent).strip()


def read_diff(state_dir: str | Path, commit: str | None) -> str:
    """The full unified diff for one iteration's ``commit`` (subject, diffstat,
    then patch, via ``git show``). Returns '' when unavailable — no commit, no
    repo, or demo mode. Never raises; callers fall back to a stored diffstat."""
    return _git_show(Path(state_dir), commit, "--stat", "--patch", "--format=%s%n")


def _coerce_rule_map(raw: object) -> dict[int, float]:
    """Best-effort ``{rule_number: score}`` from a stored map. Never raises:
    entries with non-numeric keys or values are skipped (upholds the reader's
    'never raises on malformed input' contract)."""
    out: dict[int, float] = {}
    for k, v in _as_dict(raw).items():
        try:
            out[int(k)] = float(v)
        except (TypeError, ValueError):
            continue
    return out


def _measured_rules(state_dir: Path) -> tuple[RuleScore, ...]:
    """All measured rules from the most recent verdict snapshot, weakest-first."""
    latest = max((state_dir / "after.json", state_dir / "verdict.json"), key=_mtime)
    verdict = _as_dict(_read_json(latest))
    measured = [
        RuleScore(c.get("number"), c.get("name", "?"), c.get("score") or 0.0)
        for c in verdict.get("commandments", [])
        if c.get("status") == "measured"
    ]
    measured.sort(key=lambda r: r.score)
    return tuple(measured)


def _current_iteration(status: dict) -> "CurrentIteration | None":
    """The in-flight iteration from status.json, or None when absent/done."""
    if not status or status.get("phase") == "done":
        return None
    return CurrentIteration(
        iteration=status.get("iteration", 0),
        max_iterations=status.get("max_iterations", 0),
        phase=status.get("phase", ""),
        before_score=status.get("before_score"),
        before_violations=status.get("before_violations"),
        started_at=status.get("started_at"),
    )


def read_state(state_dir: str | Path) -> CampaignState:
    """Snapshot the campaign at ``state_dir``. Never raises on malformed input."""
    state_dir = Path(state_dir)
    worktree = state_dir.parent  # the state dir is always .moses/ inside the campaign worktree
    all_rules = _measured_rules(state_dir)
    status = _as_dict(_read_json(state_dir / "status.json"))
    campaign = _as_dict(_read_json(state_dir / "campaign.json"))
    baseline = campaign.get("baseline") or {}
    best = campaign.get("best") or {}
    iterations = campaign.get("iterations") or []

    commits = list(filter(None, (it.get("commit") for it in iterations)))
    subjects = _commit_subjects(commits, worktree)

    rows = []
    for it in iterations:
        commit = it.get("commit")
        # Prefer the git commit subject; fall back to a subject stored on the
        # record (keeps the ledger self-describing when git is unavailable — e.g.
        # demo mode).
        subject = subjects.get(commit) or it.get("subject") or ""
        m = _CMD_RE.search(subject)
        rows.append(IterationRow(
            iteration=it.get("iteration", 0),
            score_before=it.get("score_before"),
            score_after=it.get("score_after"),
            violations_before=it.get("violations_before"),
            violations_after=it.get("violations_after"),
            grade_after=it.get("grade_after"),
            regression=bool(it.get("regression")),
            commit=commit,
            subject=subject,
            commandment=f"C{m.group(1)}" if m else "—",
            diffstat=it.get("diffstat") or "",
        ))

    scores = [baseline.get("score"), *(row.score_after for row in rows)]
    # the last commit's stat; else the last record's stored one (demo mode)
    diffstat = _git_show(state_dir, next(reversed(commits), None), "--stat", "--format=")
    if not diffstat and rows:
        diffstat = rows[-1].diffstat

    return CampaignState(
        exists=bool(campaign),
        target_path=campaign.get("target_path", "src/") if campaign else "",
        branch=campaign.get("branch"),
        baseline_score=baseline.get("score"),
        baseline_grade=baseline.get("grade"),
        best_score=best.get("score"),
        best_grade=best.get("grade"),
        rows=tuple(rows),
        scores=tuple(score for score in scores if score is not None),
        weakest_rules=all_rules[:6],
        all_rules=all_rules,
        baseline_rules=_coerce_rule_map(baseline.get("commandments")),
        current=_current_iteration(status),
        finished=status.get("phase") == "done",
        log_tail=read_log(state_dir)[-200:],
        last_diffstat=diffstat,
    )
