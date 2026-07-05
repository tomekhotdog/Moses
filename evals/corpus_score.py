"""Score every solution in a corpus tree with Moses -> moses_scores.json.

Deterministic half of the calibration corpus: walks ``<corpus>/<qid>/*.py``
(each question dir, e.g. ``2024_q4``, embeds the year in its name) plus the
Projects Stratum ``<corpus>/projects/<qid>/<solution dir>/`` (multi-file
solutions scored as one unit), runs ``moses.engine.run`` on each solution,
and records Score/grade/per-rule contributions. The LLM-judge half is
produced separately (see corpus_report.py).

Usage: uv run python evals/corpus_score.py --corpus evals/corpus
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from moses.config import Config
from moses.engine import run


def _question_dirs(corpus_root: Path) -> list[tuple[str, Path]]:
    """Question dirs as ``(key, path)``: flat questions plus the projects stratum.

    A question dir is any immediate subdirectory (of the corpus root, or of
    ``<corpus>/projects`` — keyed ``projects/<qid>``) containing a ``problem.md``.
    """
    out = []
    for base, prefix in ((corpus_root, ""), (corpus_root / "projects", "projects/")):
        if not base.is_dir():
            continue
        for p in sorted(base.iterdir()):
            if p.is_dir() and (p / "problem.md").exists():
                out.append((f"{prefix}{p.name}", p))
    return out


def _has_implementation(d: Path) -> bool:
    """At least one non-test .py — a tests-only tree is scaffolding, not a
    solution, and would score an inflated, meaningless A."""
    return any(
        "tests" not in f.relative_to(d).parts
        and "test" not in f.relative_to(d).parts
        and not f.name.startswith("test_")
        for f in d.rglob("*.py")
    )


def _solutions(qdir: Path) -> list[Path]:
    """Solutions in a question dir: flat ``*.py`` files plus project subdirectories."""
    files = sorted(qdir.glob("*.py"))
    dirs = sorted(
        p
        for p in qdir.iterdir()
        if p.is_dir() and not p.name.startswith((".", "_")) and _has_implementation(p)
    )
    return files + dirs


def score_corpus(corpus_root: Path) -> dict:
    """Score all question solutions under ``corpus_root`` and return the data dict.

    Solutions are either single ``.py`` files or subdirectories (Projects Stratum)
    scored as one unit; both are keyed by their basename.
    """
    corpus_root = Path(corpus_root)
    out: dict = {"questions": {}}
    for qkey, qdir in _question_dirs(corpus_root):
        solutions: dict = {}
        for sol in _solutions(qdir):
            verdict = run(sol, Config())
            commandments = {
                str(c.number): c.score_contribution
                for c in verdict.commandments
                if c.status == "measured"
            }
            solutions[sol.name] = {
                "loc": verdict.overview["non_blank_loc"],
                "moses_score": round(verdict.score, 2),
                "grade": verdict.grade,
                "commandments": commandments,
            }
        out["questions"][qkey] = solutions
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--corpus", default="evals/corpus", help="Corpus root directory")
    args = parser.parse_args(argv)

    corpus_root = Path(args.corpus)
    data = score_corpus(corpus_root)
    out_path = corpus_root / "moses_scores.json"
    out_path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {out_path} ({len(data['questions'])} questions)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
