"""A scripted fake campaign for exercising the dashboard without a real harness.

`moses loop watch --demo` animates through iterations and phases with no engine,
no `claude`, no git. `DemoDriver` writes an evolving campaign into a state dir on
a background daemon thread; `demo_script()` is the pure frame sequence (testable
without threads or sleeps).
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

# (number, name, baseline score)
_RULES: list[tuple[int, str, float]] = [
    (25, "No magic numbers", 0.0),
    (16, "DRY", 20.0),
    (18, "No empty catch", 40.0),
    (14, "Shallow nesting", 55.0),
    (11, "Small functions", 90.0),
    (12, "Low cognitive complexity", 100.0),
]

# (target, new score for target, score_after, dviol, subject, regression, diffstat)
_ITERS = [
    (25, 60.0, 81.0, -8, "moses: C25 — name magic numbers", False,
     "src/report.py | 9 +++---"),
    (16, 48.0, 83.0, -5, "moses: C16 — extract shared helper", False,
     "src/engine.py | 14 +++-----"),
    (18, 40.0, 83.0, 0, "moses: C18 — attempt (reverted)", True, ""),
    (18, 72.0, 85.0, -4, "moses: C18 — define errors out of existence", False,
     "src/loader.py | 7 ++--"),
]

_BASELINE_SCORE = 78.0
_BASELINE_VIOL = 40
_PHASES = ("judging", "engine", "verifying", "cooldown")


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
        {"number": n, "name": nm, "score_contribution": scores[n], "status": "measured"}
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
    total = len(_ITERS)

    for i, (tgt, new_score, after, dviol, subject, regressed, diffstat) in enumerate(_ITERS, 1):
        before, before_viol = score, viol
        for phase in ("judging", "engine", "verifying"):
            frames.append(Frame(
                campaign=json.loads(json.dumps(campaign)),
                status={"iteration": i, "max_iterations": total, "phase": phase,
                        "before_score": before, "before_violations": before_viol,
                        "started_at": 0},
                verdict=_verdict(scores),
                log=[f"[demo] === iteration {i}/{total} ===",
                     f"[demo] before: score={before} violations={before_viol}"]
                if phase == "judging" else
                ([f"[demo] engine working on {subject.split('—')[0].strip()}…"]
                 if phase == "engine" else []),
            ))
        if not regressed:
            scores = dict(scores)
            scores[tgt] = new_score
            score, viol = after, before_viol + dviol
        campaign["iterations"].append({
            "iteration": i, "score_before": before,
            "score_after": before if regressed else after,
            "violations_before": before_viol,
            "violations_after": before_viol if regressed else viol,
            "grade_after": _grade(before if regressed else after),
            "regression": regressed, "commit": f"demo{i}",
            "subject": subject, "diffstat": diffstat,
        })
        if not regressed and after > campaign["best"]["score"]:
            campaign["best"] = {"score": after, "grade": _grade(after)}
        frames.append(Frame(
            campaign=json.loads(json.dumps(campaign)),
            status={"iteration": i, "max_iterations": total, "phase": "cooldown",
                    "before_score": before, "before_violations": before_viol,
                    "started_at": 0},
            verdict=_verdict(scores),
            log=[f"[demo] {'REVERTED' if regressed else 'committed'} iteration {i}"],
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

    def __init__(self, state_dir: str | Path, interval: float = 1.3) -> None:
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
