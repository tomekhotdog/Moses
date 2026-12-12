"""``python -m evals.validity [--strict] [--gate]`` — run the suite, write report.md."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .checks import gate_failures, render_report, run_checks

REPORT = Path(__file__).parent / "report.md"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--strict", action="store_true", help="exit 1 if any criterion fails")
    parser.add_argument("--gate", action="store_true", help="exit 1 unless every gated criterion passes")
    args = parser.parse_args(argv)
    results = run_checks()
    REPORT.write_text(render_report(results), encoding="utf-8")
    for r in results:
        print(f"{r.status:9s} {r.name}{' [gated]' if r.gated else ''}: {r.summary}")
    failed = any(r.passed is False for r in results)
    blocking = gate_failures(results)
    if args.gate:
        print(f"gate: {', '.join(r.name for r in blocking) or 'every gated criterion passes'}")
    return 1 if (args.strict and failed) or (args.gate and blocking) else 0


if __name__ == "__main__":
    sys.exit(main())
