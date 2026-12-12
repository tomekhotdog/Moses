"""A scripted fake campaign for exercising the dashboard without a real harness.

`moses loop watch --demo` animates through iterations and phases with no engine,
no `claude`, no git. `DemoDriver` writes an evolving campaign into a state dir on
a background daemon thread; `demo_script()` is the pure frame sequence (testable
without threads or sleeps).

Each iteration stores a full unified diff on its ledger record (`diffstat`), so
the dashboard's diff viewer has real, colourisable content to show even though
there is no git in demo mode (`read_diff` falls back to this field).
"""

from __future__ import annotations

import json
import os
import threading
from dataclasses import dataclass, field
from pathlib import Path


def _atomic_write(path: Path, text: str) -> None:
    """Write via a temp file + rename so a reader never sees a half-written file."""
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


# (number, name, baseline score) — the measured rules shown in the breakdown.
_RULES: list[tuple[int, str, float]] = [
    (25, "Name magic numbers", 30.0),
    (16, "DRY", 45.0),
    (18, "Errors out of existence", 40.0),
    (14, "Shallow nesting", 55.0),
    (11, "Small functions", 62.0),
    (12, "Low cognitive complexity", 70.0),
    (3, "No pass-through methods", 80.0),
    (9, "Meaningful names", 68.0),
]

_BASELINE_SCORE = 78.0
_BASELINE_VIOL = 40


@dataclass(frozen=True)
class _Scenario:
    cmd: int
    subject: str
    patch: str  # a full unified diff (stat + patch), as `git show --stat --patch`


def _patch(path: str, bars: str, ins: int, dels: int, body: str) -> str:
    """Assemble a realistic ``git show --stat --patch`` blob: a stat summary,
    then the unified diff body. The dashboard's ``_diff_stat`` reads the summary
    for the inline card; ``diff_markup`` colours the whole thing in the viewer."""
    n = ins + dels
    parts = []
    if ins:
        parts.append(f"{ins} insertion{'s' if ins != 1 else ''}(+)")
    if dels:
        parts.append(f"{dels} deletion{'s' if dels != 1 else ''}(-)")
    summary = "1 file changed, " + ", ".join(parts)
    return (
        f" {path} | {n} {bars}\n {summary}\n\n"
        f"diff --git a/{path} b/{path}\n"
        f"index 1a2b3c4..5d6e7f8 100644\n"
        f"--- a/{path}\n+++ b/{path}\n"
        f"{body.rstrip()}\n"
    )


_SCENARIOS: list[_Scenario] = [
    _Scenario(25, "moses: C25 name grade thresholds", _patch(
        "src/report.py", "+++++-----", 5, 5,
        "@@ -6,9 +6,11 @@ def grade(score):\n"
        "-    if score >= 80:\n"
        "-        return \"A\"\n"
        "-    if score >= 65:\n"
        "-        return \"B\"\n"
        "-    if score >= 50:\n"
        "-        return \"C\"\n"
        "+    if score >= GRADE_A:\n"
        "+        return \"A\"\n"
        "+    if score >= GRADE_B:\n"
        "+        return \"B\"\n"
        "+    if score >= GRADE_C:\n"
        "+        return \"C\"\n"
        "     return \"F\"")),
    _Scenario(16, "moses: C16 extract shared config prep", _patch(
        "src/engine.py", "+++++--------", 5, 8,
        "@@ -18,14 +18,10 @@ class Engine:\n"
        "-    def run_fast(self, cb):\n"
        "-        cfg = self._load()\n"
        "-        cfg.validate()\n"
        "-        return self._score(cb, cfg)\n"
        "-\n"
        "-    def run_deep(self, cb):\n"
        "-        cfg = self._load()\n"
        "-        cfg.validate()\n"
        "-        return self._score(cb, cfg, deep=True)\n"
        "+    def run(self, cb, deep=False):\n"
        "+        cfg = self._prepared_config()\n"
        "+        return self._score(cb, cfg, deep=deep)")),
    _Scenario(18, "moses: C18 define errors out of existence", _patch(
        "src/loader.py", "++++---", 4, 3,
        "@@ -12,8 +12,9 @@ def load(path):\n"
        "-    try:\n"
        "-        return _parse(path)\n"
        "-    except Exception:\n"
        "-        pass\n"
        "+    if not path.exists():\n"
        "+        return Codebase.empty()\n"
        "+    if path.is_dir():\n"
        "+        return _parse_tree(path)\n"
        "+    return _parse(path)")),
    _Scenario(14, "moses: C14 flatten with guard clauses", _patch(
        "src/loader.py", "++++++-----", 6, 5,
        "@@ -30,11 +30,12 @@ def collect(root):\n"
        "-    for f in files:\n"
        "-        if f.suffix == \".py\":\n"
        "-            if not f.is_symlink():\n"
        "-                if f.stat().st_size:\n"
        "-                    out.append(f)\n"
        "+    for f in files:\n"
        "+        if f.suffix != \".py\" or f.is_symlink():\n"
        "+            continue\n"
        "+        if not f.stat().st_size:\n"
        "+            continue\n"
        "+        out.append(f)")),
    _Scenario(11, "moses: C11 split oversized render()", _patch(
        "src/report/terminal.py", "+++------", 3, 6,
        "@@ -40,12 +40,6 @@ def render(v):\n"
        "-    header = _build_header(v)\n"
        "-    body = _build_body(v)\n"
        "-    footer = _build_footer(v)\n"
        "-    out = header + body + footer\n"
        "-    return out\n"
        "+    parts = (_build_header(v), _build_body(v), _build_footer(v))\n"
        "+    return _compose(parts)")),
    _Scenario(12, "moses: C12 reduce cognitive complexity", _patch(
        "src/commandments/c12.py", "++++----", 2, 6,
        "@@ -12,10 +12,6 @@ def evaluate(cb, cfg):\n"
        "-    total = 0\n"
        "-    for fn in cb.functions:\n"
        "-        if fn.cc is not None:\n"
        "-            if fn.cc > cfg.budget:\n"
        "-                total += fn.cc - cfg.budget\n"
        "+    over = (fn.cc - cfg.budget for fn in cb.functions\n"
        "+            if (fn.cc or 0) > cfg.budget)\n"
        "+    total = sum(over)")),
    _Scenario(3, "moses: C3 inline pass-through delegates", _patch(
        "src/models.py", "++------", 0, 6,
        "@@ -50,9 +50,3 @@ class Bag:\n"
        "-    def size(self):\n"
        "-        return self._items.size()\n"
        "-\n"
        "-    def clear(self):\n"
        "-        return self._items.clear()\n"
        "-")),
    _Scenario(9, "moses: C9 name the Tablet's share and quantiles", _patch(
        "src/tablets.py", "+++---", 3, 3,
        "@@ -150,5 +150,5 @@ def _measure_tablet(tablet, found, population, masses):\n"
        "-    s = _share(tablet, found, population, masses)\n"
        "-    q = load_benchmark().tablet(tablet.name)\n"
        "-    r = score_from_share(s, q)\n"
        "+    flagged_share = _share(tablet, found, population, masses)\n"
        "+    quantiles = load_benchmark().tablet(tablet.name)\n"
        "+    score = score_from_share(flagged_share, quantiles)")),
    _Scenario(25, "moses: C25 name retry budget", _patch(
        "src/cli.py", "++--", 2, 2,
        "@@ -20,4 +20,4 @@ def judge(path):\n"
        "-    for _ in range(3):\n"
        "-        if _try(path, timeout=5):\n"
        "+    for _ in range(MAX_RETRIES):\n"
        "+        if _try(path, timeout=REQUEST_TIMEOUT_S):\n"
        "             break")),
    _Scenario(16, "moses: C16 dedup HTML escaping", _patch(
        "src/report/html.py", "+++++-----", 5, 5,
        "@@ -8,11 +8,11 @@ def _cell(text):\n"
        "-    text = text.replace(\"&\", \"&amp;\")\n"
        "-    text = text.replace(\"<\", \"&lt;\")\n"
        "-    text = text.replace(\">\", \"&gt;\")\n"
        "-    return f\"<td>{text}</td>\"\n"
        "+    return f\"<td>{_escape(text)}</td>\"\n"
        "+\n"
        "+def _row(cells):\n"
        "+    return \"<tr>\" + \"\".join(_cell(c) for c in cells) + \"</tr>\"")),
    _Scenario(14, "moses: C14 early-return on empty tree", _patch(
        "src/engine.py", "++++---", 4, 3,
        "@@ -30,10 +30,11 @@ def run(root, config):\n"
        "-    if cb.files:\n"
        "-        results = [_apply(r, cb) for r in RULES]\n"
        "-        return Verdict(results)\n"
        "+    if not cb.files:\n"
        "+        return Verdict.empty(root)\n"
        "+    results = [_apply(r, cb) for r in RULES]\n"
        "+    return Verdict(results)")),
    _Scenario(11, "moses: C11 extract hotspot ranker", _patch(
        "src/models.py", "+++------", 3, 6,
        "@@ -70,12 +70,6 @@ class Verdict:\n"
        "-        scored = []\n"
        "-        for f in self.files:\n"
        "-            sev = sum(h.severity for h in f.hits)\n"
        "-            scored.append((sev, f))\n"
        "-        scored.sort(reverse=True)\n"
        "-        return scored[:10]\n"
        "+        return _rank_hotspots(self.files, limit=10)")),
]


@dataclass(frozen=True)
class _Step:
    scenario: int
    dscore: float   # score gained on a successful commit
    rule_gain: float  # how far the targeted rule's own score climbs
    dviol: int      # violation delta on success (negative = fewer violations)
    regression: bool  # a reverted attempt (no score/rule movement)


# A 20-iteration arc: steady climb from B to A with three reverted attempts,
# each targeted rule revisited so its bar visibly climbs across the campaign.
_STEPS: list[_Step] = [
    _Step(0, 0.9, 14, -2, False),
    _Step(1, 1.1, 12, -3, False),
    _Step(2, 0.8, 15, -2, False),
    _Step(3, 0.7, 10, -1, False),
    _Step(4, 0.0, 0, 0, True),    # revert
    _Step(4, 1.0, 12, -2, False),
    _Step(5, 0.6, 9, -1, False),
    _Step(6, 0.5, 8, -1, False),
    _Step(7, 0.8, 11, -2, False),
    _Step(8, 0.6, 10, -1, False),
    _Step(9, 0.7, 9, -2, False),
    _Step(10, 0.0, 0, 0, True),   # revert
    _Step(10, 0.6, 8, -1, False),
    _Step(11, 0.7, 10, -2, False),
    _Step(0, 0.4, 8, -1, False),
    _Step(5, 0.5, 7, -1, False),
    _Step(2, 0.0, 0, 0, True),    # revert
    _Step(2, 0.6, 9, -1, False),
    _Step(1, 0.4, 7, -1, False),
    _Step(7, 0.5, 8, -1, False),
]

_PHASES = ("judging", "engine", "verifying")


@dataclass
class Frame:
    campaign: dict
    status: dict
    verdict: dict
    log: list[str] = field(default_factory=list)


def _grade(score: float) -> str:
    return "A" if score >= 80 else "B" if score >= 65 else "C"


def _verdict(scores: dict[int, float]) -> dict:
    return {"commandments": [
        {"number": n, "name": nm, "score": round(scores[n], 1),
         "status": "measured"}
        for n, nm, _ in _RULES
    ]}


def demo_script() -> list[Frame]:
    """The full scripted sequence of dashboard states, oldest first."""
    scores = {n: base for n, _, base in _RULES}
    baseline = {
        "score": _BASELINE_SCORE, "grade": _grade(_BASELINE_SCORE),
        "violations": _BASELINE_VIOL,
        "commandments": {str(n): base for n, _, base in _RULES},
    }
    campaign = {
        "target_path": "src/", "branch": "moses/demo",
        "baseline": baseline, "best": dict(baseline), "iterations": [],
    }
    frames: list[Frame] = []
    score, viol = _BASELINE_SCORE, _BASELINE_VIOL
    total = len(_STEPS)

    for i, step in enumerate(_STEPS, 1):
        sc = _SCENARIOS[step.scenario]
        before, before_viol = score, viol
        for phase in _PHASES:
            if phase == "judging":
                log = [f"[demo] === iteration {i}/{total} ===",
                       f"[demo] before: score={before} violations={before_viol}"]
            elif phase == "engine":
                log = [f"[demo] engine → C{sc.cmd}: {sc.subject.split(':', 1)[1].strip()}"]
            else:
                log = ["[demo] verifying score & violations…"]
            frames.append(Frame(
                campaign=json.loads(json.dumps(campaign)),
                status={"iteration": i, "max_iterations": total, "phase": phase,
                        "before_score": before, "before_violations": before_viol,
                        "started_at": 0},
                verdict=_verdict(scores),
                log=log,
            ))

        if not step.regression:
            scores = dict(scores)
            if sc.cmd in scores:
                scores[sc.cmd] = min(100.0, scores[sc.cmd] + step.rule_gain)
            score = round(before + step.dscore, 1)
            viol = before_viol + step.dviol

        after_score = before if step.regression else score
        after_viol = before_viol if step.regression else viol
        campaign["iterations"].append({
            "iteration": i, "score_before": before, "score_after": after_score,
            "violations_before": before_viol, "violations_after": after_viol,
            "grade_after": _grade(after_score), "regression": step.regression,
            "commit": f"demo{i}", "subject": sc.subject, "diffstat": sc.patch,
        })
        if not step.regression and after_score > campaign["best"]["score"]:
            campaign["best"] = {"score": after_score, "grade": _grade(after_score)}

        cool_log = ([f"[demo] REVERTED iteration {i} (no improvement)"]
                    if step.regression else
                    [f"[demo] improved: {before} → {after_score}, "
                     f"viol {before_viol} → {after_viol}",
                     f"[demo] committed @ demo{i}"])
        frames.append(Frame(
            campaign=json.loads(json.dumps(campaign)),
            status={"iteration": i, "max_iterations": total, "phase": "cooldown",
                    "before_score": before, "before_violations": before_viol,
                    "started_at": 0},
            verdict=_verdict(scores),
            log=cool_log,
        ))

    # Terminal frame: campaign complete.
    frames.append(Frame(
        campaign=json.loads(json.dumps(campaign)),
        status={"iteration": total, "max_iterations": total, "phase": "done",
                "before_score": None, "before_violations": None, "started_at": 0},
        verdict=_verdict(scores),
        log=["[demo] campaign complete"],
    ))
    return frames


class DemoDriver:
    """Writes the demo script into ``state_dir`` frame-by-frame on a daemon thread."""

    def __init__(self, state_dir: str | Path, interval: float = 1.0) -> None:
        self.state_dir = Path(state_dir)
        self.interval = interval
        self.frames = demo_script()
        self.max_iterations = max((f.status["max_iterations"] for f in self.frames), default=0)
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def write_frame(self, frame: Frame) -> None:
        self.state_dir.mkdir(parents=True, exist_ok=True)
        _atomic_write(self.state_dir / "campaign.json", json.dumps(frame.campaign))
        _atomic_write(self.state_dir / "status.json", json.dumps(frame.status))
        _atomic_write(self.state_dir / "verdict.json", json.dumps(frame.verdict))
        if frame.log:
            with (self.state_dir / "loop.log").open("a", encoding="utf-8") as fh:
                for line in frame.log:
                    fh.write(line + "\n")

    def _run(self) -> None:
        for frame in self.frames:
            if self._stop.is_set():
                return
            self.write_frame(frame)
            self._stop.wait(self.interval)

    def start(self) -> None:
        self.write_frame(self.frames[0])  # something to show immediately
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
