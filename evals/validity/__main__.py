"""``python -m evals.validity [--strict]`` — run the suite, write report.md."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .checks import ALL_CHECKS, render_report

REPORT = Path(__file__).parent / "report.md"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--strict", action="store_true", help="exit 1 if any criterion fails")
    args = parser.parse_args(argv)
    results = [check() for check in ALL_CHECKS]
    REPORT.write_text(render_report(results), encoding="utf-8")
    for r in results:
        print(f"{r.status:9s} {r.name}: {r.summary}")
    failed = any(r.passed is False for r in results)
    return 1 if args.strict and failed else 0


if __name__ == "__main__":
    sys.exit(main())
