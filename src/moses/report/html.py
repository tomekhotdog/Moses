"""Standalone, self-contained HTML report (minimal-brutalism + pastel)."""

from __future__ import annotations

import html as _html

from ..models import Verdict
from ..prompts import hint_for
from . import strict_note, suppression_lines, tablet_note, worst_violations

VIOLATION_ROWS = 50

_GRADE_BG = {
    "A": "#bde8c4",
    "B": "#cdeac0",
    "C": "#fdf6b2",
    "D": "#fde2c4",
    "E": "#f8c9c4",
    "F": "#f4b6b0",
}

_CSS = """
:root { --ink:#1a1a1a; --line:#1a1a1a; --bg:#faf7f2; }
* { box-sizing: border-box; }
body { font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
  background: var(--bg); color: var(--ink); margin: 0; padding: 2rem; line-height: 1.5; }
.wrap { max-width: 980px; margin: 0 auto; }
.hero { border: 3px solid var(--line); padding: 1.5rem; margin-bottom: 1.5rem; }
.hero h1 { margin: 0 0 .5rem; letter-spacing: .3em; font-size: 1rem; }
.score { font-size: 3.5rem; font-weight: 700; }
.grade { display: inline-block; padding: .2rem 1rem; border: 3px solid var(--line);
  font-size: 2rem; font-weight: 700; margin-left: 1rem; }
.meta { font-size: .8rem; opacity: .7; margin-top: .5rem; }
table { width: 100%; border-collapse: collapse; margin: 1rem 0; }
th, td { border: 1px solid var(--line); padding: .4rem .6rem; text-align: left; font-size: .85rem; }
th { background: #efe9df; }
td.num, td.r { text-align: right; }
.bar { height: 10px; border: 1px solid var(--line); background: #fff; }
.bar > span { display: block; height: 100%; background: #9ad0c2; }
.sec { border: 3px solid var(--line); padding: 1rem 1.25rem; margin-bottom: 1.5rem; }
.sec h2 { margin: 0 0 .75rem; font-size: 1rem; letter-spacing: .15em; }
.viol { font-size: .78rem; opacity: .85; }
.pill { display:inline-block; padding:0 .4rem; border:1px solid var(--line); margin:0 .2rem .2rem 0; font-size:.75rem;}
"""


def _esc(s) -> str:
    return _html.escape(str(s))


def _bar(score: float) -> str:
    pct = max(0.0, min(100.0, score))
    return f'<div class="bar"><span style="width:{pct:.0f}%"></span></div>'


def _score(score: float | None) -> str:
    return "—" if score is None else f"{score:.1f}"


def _percent(share: float | None) -> str:
    return "—" if share is None else f"{100 * share:.1f}%"


def _tablet_section(tablet, note: str = "") -> str:
    rows = "".join(
        f"<tr><td class='num'>{row['number']}</td>"
        f"<td>{_esc(row['name'])}<div class='viol'>{_esc(row.get('error') or hint_for(row['number']))}</div></td>"
        f"<td class='num'>{row['violation_count']}</td>"
        f"<td class='num'>{_percent(row['flagged_share'])}</td>"
        f"<td class='r'>{_score(row['score'])}</td>"
        f"<td>{_bar(row['score'] or 0.0)}</td>"
        f"<td>{_esc(row['status'])}</td></tr>"
        for row in tablet.commandments
    )
    return (
        f"<div class='sec'><h2>{_esc(tablet.name.upper())} · {_score(tablet.score)}</h2>"
        f"{_bar(tablet.score or 0.0)}"
        f"<div class='meta'>{_percent(tablet.flagged_share)} flagged · {_esc(tablet.status)}"
        f"{' · ' + _esc(note) if note else ''}</div>"
        "<table><tr><th>#</th><th>Commandment</th><th>Violations</th><th>Flagged</th>"
        f"<th>Score</th><th></th><th>Status</th></tr>{rows}</table></div>"
    )


def _hotspot_section(verdict: Verdict) -> str:
    if not verdict.hotspots:
        return ""
    rows = "".join(
        f"<tr><td>{_esc(h['file'])}</td>"
        f"<td class='num'>{_percent(h['contribution'])}</td>"
        "<td>"
        + "".join(
            f"<span class='pill'>{_esc(name)} {_percent(part)}</span>"
            for name, part in sorted(h["tablets"].items(), key=lambda item: -item[1])
        )
        + "</td><td>"
        + "".join(f"<span class='pill'>#{n}×{count}</span>" for n, count in h["commandment_hits"].items())
        + "</td></tr>"
        for h in verdict.hotspots
    )
    return (
        "<div class='sec'><h2>HOTSPOTS</h2><table>"
        "<tr><th>File</th><th>Share</th><th>Tablets</th><th>Commandments hit</th></tr>"
        f"{rows}</table></div>"
    )


def _violation_section(verdict: Verdict) -> str:
    worst = worst_violations(verdict, VIOLATION_ROWS)
    if not worst:
        return ""
    rows = "".join(
        f"<tr><td class='num'>{v.commandment}</td><td>{_esc(v.reason)}</td>"
        f"<td>{_esc(v.file)}:{v.line}{'' if v.line == v.end_line else f'-{v.end_line}'}</td>"
        f"<td>{_esc(v.symbol)}</td></tr>"
        for v in worst
    )
    return (
        f"<div class='sec'><h2>WORST VIOLATIONS · {len(worst)} OF {len(verdict.violations)}</h2>"
        "<table><tr><th>#</th><th>Reason</th><th>Where</th><th>Symbol</th></tr>"
        f"{rows}</table></div>"
    )


def _suppression_section(verdict: Verdict) -> str:
    lines = suppression_lines(verdict)
    if not lines:
        return ""
    items = "".join(f"<li>{_esc(line)}</li>" for line in lines)
    return f"<div class='sec'><h2>SUPPRESSIONS</h2><ul>{items}</ul></div>"


def _skipped_section(verdict: Verdict) -> str:
    if not verdict.skipped_files:
        return ""
    items = "".join(f"<li>{_esc(s['file'])}: {_esc(s['reason'])}</li>" for s in verdict.skipped_files)
    return f"<div class='sec'><h2>SKIPPED FILES</h2><ul>{items}</ul></div>"


def render_html(verdict: Verdict) -> str:
    grade_bg = _GRADE_BG.get(verdict.grade or "", "#eee")
    ov = verdict.overview
    meta = verdict.meta
    grade = verdict.grade or "—"

    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Moses Report — Grade {_esc(grade)}</title>
<style>{_CSS}</style></head>
<body><div class="wrap">
<div class="hero" style="background:{grade_bg}">
  <h1>M O S E S</h1>
  <span class="score">{_score(verdict.score)}</span>
  <span class="grade">{_esc(grade)}</span>
  {f'<div class="meta">{_esc(strict_note(verdict))}: suppressed Violations counted</div>' if strict_note(verdict) else ''}
  <div class="meta">Score: the mean of the Tablets ·
    {ov.get('file_count', 0)} files · {ov.get('loc', 0)} LOC ·
    v{_esc(meta.get('tool_version',''))} · {_esc(meta.get('timestamp',''))}</div>
</div>
{''.join(_tablet_section(t, tablet_note(verdict, t)) for t in verdict.tablets)}
{_suppression_section(verdict)}
{_hotspot_section(verdict)}
{_violation_section(verdict)}
{_skipped_section(verdict)}
</div></body></html>
"""
