"""Build the history stratum of the Projects Stratum from git tags of Moses itself.

For each tag/ref, exports ``src/moses`` via ``git archive`` into
``<out>/moses_<safe_tag>/snapshot/`` and writes a ``problem.md`` so the
snapshot is a scorable corpus question. Output lands in a gitignored path
(``evals/corpus/projects/moses_*/``).

Usage: uv run python -m evals.build_history_stratum --tags v0.1.0,v0.2.0

Notes: snapshots extract to <out>/moses_<tag>/snapshot/src/moses/... (the git
archive prefix is preserved; corpus discovery rglobs, so the nesting is fine).
_safe_tag collapses '.' and '/' to '-', so v1.0.0 and v1-0-0 would collide —
acceptable given real tag conventions.
"""

from __future__ import annotations

import argparse
import subprocess
from pathlib import Path


def _safe_tag(tag: str) -> str:
    return tag.replace("/", "-").replace(".", "-")


def build_snapshot(tag: str, out_root: Path) -> Path:
    """Export ``src/moses`` at ``tag`` into a corpus question dir; return it."""
    qdir = out_root / f"moses_{_safe_tag(tag)}"
    snapshot = qdir / "snapshot"
    snapshot.mkdir(parents=True, exist_ok=True)
    archive = subprocess.run(
        ["git", "archive", tag, "src/moses"],
        check=True,
        capture_output=True,
    )
    subprocess.run(
        ["tar", "-x", "-C", str(snapshot)],
        input=archive.stdout,
        check=True,
    )
    (qdir / "problem.md").write_text(
        f"Moses itself at tag {tag}: judge holistic code quality of src/moses.\n",
        encoding="utf-8",
    )
    return qdir


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--tags", required=True, help="Comma-separated git tags/refs to snapshot"
    )
    parser.add_argument(
        "--out", default="evals/corpus/projects", help="Output directory for question dirs"
    )
    args = parser.parse_args(argv)

    out_root = Path(args.out)
    for tag in [t.strip() for t in args.tags.split(",") if t.strip()]:
        qdir = build_snapshot(tag, out_root)
        n_files = sum(1 for _ in qdir.rglob("*.py"))
        print(f"Built {qdir} ({n_files} Python files) from {tag}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
