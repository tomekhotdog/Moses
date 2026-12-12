"""Per-Commandment hint strings shown in reports and served by ``moses prompt N``.

The richer refactoring briefs live in ``data/commandment_prompts.toml``; this
module loads them and falls back to a one-line hint built from descriptions.
Given a Verdict, a brief also targets the Commandment's Violations in it.
"""

from __future__ import annotations

import functools
import tomllib
from importlib import resources

from .commandments.descriptions import DESCRIPTIONS
from .models import Verdict

TARGET_ROWS = 50

# Short hints displayed in HTML/terminal reports.
HINTS: dict[int, str] = {
    1: "Deepen modules: more implementation behind a smaller interface.",
    2: "Reduce a class's references to imported names (CBO).",
    3: "Remove pass-through methods that just forward to another callable.",
    5: "Move required parameters into the callee; give sensible defaults.",
    6: "Design APIs so errors can't occur, rather than raising.",
    7: "Docstring public APIs; with-blocks for resources; no import-time effects, unused imports, or eval/exec.",
    8: "Break import cycles; shrink god modules and excessive fan-out.",
    9: "Name things: no cryptic single letters in wide scopes, no 2-char public APIs.",
    10: "Pick one verb per concept: get_ or fetch_, not both.",
    11: "Split functions whose statements run over the Budget.",
    12: "Lower cognitive and cyclomatic complexity per function.",
    13: "Fewer parameters; bundle related ones into a value object.",
    14: "Flatten nesting via early returns and guard clauses.",
    15: "Separate commands (mutate) from queries (return).",
    16: "Extract Clones: runs of statements repeated with only names and literals changed.",
    17: "Delete commented-out code; rely on version control.",
    18: "Never swallow exceptions with an empty catch.",
    20: "Kill surviving mutants with assertions that check what the code computes.",
    21: "Increase class cohesion (lower LCOM4).",
    22: "Honour the Law of Demeter; avoid long attribute chains.",
    23: "Narrow each local variable's live range.",
    24: "Prefer immutability; avoid reassigning locals.",
    25: "Replace magic numbers with named constants.",
    26: "Add tests: cover source with asserting test functions.",
    28: "Type parameters with your ABCs/Protocols, not concrete implementation classes.",
    29: "Prefer composition over deep inheritance.",
    31: "Contain class complexity (lower WMC).",
    32: "Drop guards against what cannot happen: stacked try blocks, chained .get, isinstance ladders.",
    33: "Delete unreachable code, unused private definitions and unread parameters.",
    34: "Make comments say why: no restating, banners, TODO debris or bare suppressions.",
}


@functools.lru_cache(maxsize=1)
def _load_briefs() -> dict:
    try:
        text = resources.files("moses.data").joinpath("commandment_prompts.toml").read_text(
            encoding="utf-8"
        )
    except (FileNotFoundError, ModuleNotFoundError, OSError):
        return {}
    return tomllib.loads(text)


def hint_for(number: int) -> str:
    return HINTS.get(number, DESCRIPTIONS.get(number, ("", ""))[0])


def brief_for(number: int) -> dict:
    """The structured curated brief for a Commandment (``summary``,
    ``target_shape``, ``violation_shape``, ``anti_patterns``, ``interactions``),
    or ``{}`` when none is curated. Deep accessor over the packaged TOML so
    callers never touch the file or its key encoding."""
    data = _load_briefs()
    entry = data.get(str(number)) or data.get(number)
    return entry if isinstance(entry, dict) else {}


def prompt_for(number: int, verdict: Verdict | None = None) -> str:
    """Return the full curated refactoring brief for a Commandment; with a
    Verdict, followed by the Commandment's standing in it and its Violations."""
    data = _load_briefs()
    key = str(number)
    entry = data.get(key) or data.get(number)
    name = DESCRIPTIONS.get(number, ("Unknown", ""))[0]
    target = "" if verdict is None else _target(number, verdict)
    if not entry:
        return f"# Commandment {number}: {name}\n\n{hint_for(number)}\n{target}"

    lines = [f"# Commandment {number}: {entry.get('name', name)}", ""]
    for section in ("summary", "target_shape", "violation_shape", "anti_patterns", "interactions"):
        if section in entry:
            lines.append(f"## {section.replace('_', ' ').title()}")
            value = entry[section]
            if isinstance(value, list):
                lines.extend(f"- {item}" for item in value)
            else:
                lines.append(str(value))
            lines.append("")
    return "\n".join(lines) + target


def _target(number: int, verdict: Verdict) -> str:
    """The Commandment's row in ``verdict`` and its unsuppressed Violations,
    worst-placed first; at most ``TARGET_ROWS`` are listed."""
    row = next((r for r in verdict.commandments if r["number"] == number), None)
    lines = ["", "## In this Codebase"]
    if row is None:
        lines.append("Not run (disabled, or #20 without --deep).")
        return "\n".join(lines) + "\n"
    share = "—" if row["flagged_share"] is None else f"{100 * row['flagged_share']:.1f}%"
    score = "—" if row["score"] is None else f"{row['score']:.1f}"
    own = [v for v in verdict.violations if v.commandment == number]
    found = [v for v in own if not v.suppressed]
    suppressed = f" ({len(own) - len(found)} suppressed)" if len(own) > len(found) else ""
    lines.append(
        f"{row['status']} · Tablet {row['tablet']} · score {score} · {share} flagged · "
        f"{len(found)} Violations{suppressed}"
    )
    found.sort(key=lambda v: (v.line - v.end_line, v.file, v.line))
    for v in found[:TARGET_ROWS]:
        span = f"{v.line}" if v.line == v.end_line else f"{v.line}-{v.end_line}"
        symbol = f" ({v.symbol})" if v.symbol else ""
        lines.append(f"- {v.file}:{span} {v.reason}{symbol}")
    if len(found) > TARGET_ROWS:
        lines.append(f"- … and {len(found) - TARGET_ROWS} more")
    return "\n".join(lines) + "\n"
