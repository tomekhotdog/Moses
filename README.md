# Moses — Code Quality Oracle

![Moses](Moses.png)

**Judge your Python codebase against 31 design Commandments. Score 0–100, get a Grade A–F, and run autonomous improvements via the RALPH loop — watched live in a terminal dashboard.**

## What is Moses?

A static code quality oracle that reads a Python source tree and judges it against design principles distilled from Ousterhout (*A Philosophy of Software Design*), Martin (*Clean Code*), McConnell (*Code Complete*), and the Gang of Four. It produces:

- **Score** (0–100) and **Grade** (A–F)
- Per-Commandment metrics and violations
- Ranked **Hotspots** (files dragging the Score down)
- Machine-readable **JSON** and styled **HTML** reports
- An impartial baseline for improvement campaigns

The scorer is **pure Python + radon** — deterministic, no LLM, no network. An LLM only appears in the optional autonomous *loop*, where it serves as the developer making improvements. Moses stays the judge.

## Quick Start

```bash
pip install -e .
moses judge src/
```

Or with `uv`:

```bash
uv sync
uv run moses judge src/
```

## CLI

```
moses judge <path> [--json out.json] [--html out.html] [--deep]
moses prompt <N>                    # curated brief for Commandment N
moses loop init <repo> [--in-place] # start an improvement campaign
moses loop run --worktree <wt>      # run autonomous improvements (headless)
moses loop watch <repo> [--in-place] [--max-iterations N]  # launch + live TUI dashboard (detached)
moses loop watch --worktree <wt> --attach                  # attach to a running campaign (view only)
moses loop watch --demo                                     # dashboard against a fake campaign
moses loop stop --worktree <wt>     # stop a detached campaign
moses loop check --worktree <wt>    # validate campaign audit trail
moses loop status --worktree <wt>   # progress summary
```

The dashboard needs the optional `tui` extra: `uv sync --extra tui` (or `pip install 'moses[tui]'`).

Exit codes: `0` for grades A/B/C, `1` for D/E, `2` for F.

## The 31 Commandments

| # | Status |
|----|--------|
| 1–18, 20–31 | ✅ Implemented (30 rules; 29 in the MVP scoring set, C4 implemented but held out) |
| 19 | 📋 Planned |

See [`docs/commandments.md`](docs/commandments.md) for details. Per-rule briefs in [`docs/commandments/NN-*.md`](docs/commandments/).

## The Autonomous Loop (RALPH)

> **Experimental on repositories other than Moses.** The Loop accepts a change
> on Score and Violation count alone; it does not run the project's tests.
> It is not a read-only audit: it commits to a `moses/loop-*` branch in a
> separate worktree (or to the current branch with `--in-place`), and leaves
> that branch, the worktree and a `/.moses/` line in `.git/info/exclude`
> behind. Point it at a repository root; `moses judge` is the read-only path.

Run an improvement campaign:

```bash
moses loop init my-repo
moses loop run --worktree my-repo/.moses-loop
```

The harness:
1. **Judges** the codebase and records a baseline Verdict
2. **Hands off** to a coding engine (Claude, Codex, or none) with `prompt.md` + `verdict.json`
3. **Verifies** the change improved the Score and didn't raise violations
4. **Commits** the improvement
5. **Records** an audit trail in `campaign.json`

Honest, monotonic improvement only — regressions are reverted, never recorded.

### Live dashboard

`moses loop watch` launches a campaign and renders it live (Textual), in a vivid
pastel theme. `moses loop run` remains the headless path; the dashboard is a
read-only view over the same `campaign.json`/`loop.log`, so the two never diverge.

The harness runs **detached**: quitting the dashboard (`q`) leaves the campaign
running. Re-run `moses loop watch` (or `--attach`) to reattach, and `moses loop
stop` to end it. Every panel is a rounded, titled card in the pastel theme: the
in-flight iteration (phase, spinner, elapsed, target), per-rule score movement vs
baseline, and the live log. Try it with no setup via `moses loop watch --demo` (a
scripted 20-iteration fake campaign — no engine/auth — with full per-iteration
diffs to explore via `↵`/`d`).

```
╭─ Campaign ─────────────────────────────────── 08:41 ╮
│ baseline 82.3 A     best 84.9 A     iter 4/10        │
│ Score ▁▃▄▆▇   82.3 → 84.9  (+2.6)                    │
╰─────────────────────────────────────────────────────╯
╭─ In flight ─────────────────────────────────────────╮
│ Iteration 4/10  ⠋ engine   00:23   target: C14       │
╰─────────────────────────────────────────────────────╯
╭─ Iterations (↑↓ select · ↵/d full diff) ╮╭ Commandments ╮
│ #  Cmd  Before After ΔViol              ││ C16 ██···  0.0│
│ 1  C25  82.3   83.1   -6  ✓             ││ C25 ████·· 22 │
│ 2  C16  83.1   83.1    0  revert        ││ C18 █████· 55 │
│ 3  C18  83.1   84.0   -3  ✓  ◀ selected ││ C14 ██████ 72 │
╰─────────────────────────────────────────╯╰──────────────╯
╭─ Change ────────────────────────────────╮
│ moses: C18 define errors out of existence│
│  src/loader.py | 7 ++--                  │
│ ↵ / d  full diff                         │
╰─────────────────────────────────────────╯
╭─ Log ───────────────────────────────────────────────╮
│ 08:41:19 improved: 84.0 -> 84.9, viol 61 -> 58       │
│ 08:41:20 committed @ 9a3f1c2                          │
╰─────────────────────────────────────────────────────╯
  q Quit   d Full diff   c Commandments   ↑↓ Scroll log
```

Keys: `q` quit (detaches — the harness keeps running), `↑/↓` select an iteration,
`↵`/`d` open its **full colourised diff** in a scrollable overlay, `↑/↓` scroll
the log. Selecting a row updates the inline **Change** card (subject + diffstat);
`d` opens the complete patch. Press `c` for the **Commandments explorer** — an
arrow-navigable list of the measured rules beside a detail card showing each
rule's live score/Δ, heuristic, description, ideal/smell shapes, anti-patterns,
and interactions (all drawn from the packaged briefs, the same content
`moses prompt <N>` serves). On completion a bordered summary card shows the
grade transition, headline score/gain/best, improved vs reverted counts, the
trajectory sparkline, and the biggest per-rule movers vs baseline — and you can
**toggle** between it and the detailed view with `s` (`esc` returns to the
detail; `s` reopens the summary), so no detail is lost once the campaign ends.

## Architecture

```
src/moses/
  ├── engine.py              # core scorer: iterates 31 Commandments
  ├── commandments/          # rule implementations (30 of 31)
  ├── loader.py              # load codebase, ignore vendored/test dirs
  ├── config.py              # weights, enabled-set, deep mode
  ├── cli.py                 # judge/prompt/loop commands
  ├── loop_runner.py         # loop_init/run/spawn/check/status
  ├── loop_watch.py          # pure CampaignState reader for the dashboard
  ├── loop_tui.py            # Textual live dashboard (moses loop watch)
  ├── models.py              # SourceFile, Codebase, Verdict, etc.
  ├── report/                # terminal + HTML rendering
  ├── loop_template/         # prompt.md, ralph.sh, check_invariants.py
  └── data/                  # commandment_prompts.yaml
tests/
  ├── unit/                  # rule, engine, config, reader + TUI tests
  └── integration/           # CLI, loop, harness, watch, spawn tests
docs/
  ├── spec.md                # architecture & design
  ├── commandments.md        # rule reference
  ├── language.md            # canonical terminology
  ├── lessons.md             # build lessons & gotchas
  └── commandments/          # 31 per-rule briefs
evals/
  ├── analyse_campaign.py    # summarise loop progress
  └── build_per_iter_presentation.py  # render iteration report
```

## Scoring

```
Score = Σ (wᵢ · Sᵢ) / Σ wᵢ    for enabled, measured rules only
```

**Key invariant:** Disabling a rule never pads the Score with a free 100. Both numerator and denominator exclude disabled/unmeasured rules.

| Grade | Score |
|-------|-------|
| A | ≥ 80 |
| B | ≥ 65 |
| C | ≥ 50 |
| D | ≥ 35 |
| E | ≥ 20 |
| F | < 20 |

## Self-Hosted

Moses judges itself:

```bash
moses judge src/moses
# Score 80.7/100  Grade A
```

## Tests

```bash
uv run pytest
# 851 passed, 1 skipped
```

Unit tests cover cheap rules, heavier structural rules, engine, config, models, and the dashboard reader/render helpers. Integration tests cover CLI (judge, prompt, JSON/HTML output) and the loop (init, run, spawn, watch, harness, status, check, invariant validation).

## Design Principles

1. **Pure scorer:** stdlib + radon only; deterministic; no network calls
2. **Per-rule isolation:** each rule wrapped in try/except; failures become `status="error"` and never abort the run
3. **Honest audit trail:** the loop records only unprompted, monotonic improvements
4. **Opt-in complexity:** mutation testing (#20) requires `--deep`; disabled rules never inflate the Score
5. **Reproducible:** same source → same Score, same Verdict JSON

## Docs & Resources

- [`docs/spec.md`](docs/spec.md) — full specification
- [`docs/commandments.md`](docs/commandments.md) — all 31 rules at a glance
- [`docs/language.md`](docs/language.md) — canonical terminology
- [`docs/lessons.md`](docs/lessons.md) — build lessons, gotchas, design decisions
- [`docs/commandments/NN-*.md`](docs/commandments/) — per-Commandment briefs (31 files)

## Author

Built as a code quality oracle inspired by Ousterhout, Martin, McConnell, and the GoF. Implemented with Python, AST analysis, and radon.

---

**Status:** 30 of 31 rules implemented (29 in the MVP scoring set; only #19 remains planned). Self-hosted at Grade A (80.7). Autonomous campaigns with a live terminal dashboard.
