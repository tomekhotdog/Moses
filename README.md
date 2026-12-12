# Moses — Code Quality Oracle

![Moses](Moses.png)

**Judge your Python codebase against 33 design Commandments in seven Tablets. Score 0–100, get a Grade A–F, and run autonomous improvements via the RALPH loop — watched live in a terminal dashboard.**

## What is Moses?

A static code quality oracle that reads a Python source tree and judges it against design principles distilled from Ousterhout (*A Philosophy of Software Design*), Martin (*Clean Code*), McConnell (*Code Complete*), and the Gang of Four. It produces:

- **Score** (0–100) and **Grade** (A–F)
- Seven **Tablet** scores, each with the share of code its Commandments flag
- Every **Violation**: Commandment, reason, file, line span, symbol
- Ranked **Hotspots** (files weighing most in the Tablets)
- Machine-readable **JSON** and styled **HTML** reports
- An impartial baseline for improvement campaigns

The scorer is **pure Python (stdlib `ast`)** — deterministic, no LLM, no network. An LLM only appears in the optional autonomous *loop*, where it serves as the developer making improvements. Moses stays the judge.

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
moses judge <path> [--json out.json] [--html out.html] [--deep] [--disable N] [--config pyproject.toml]
moses prompt <N> [<path>]           # curated brief for Commandment N (+ its Violations in <path>)
moses loop init <repo> [--in-place] # start an improvement campaign
moses loop run --worktree <wt>      # run autonomous improvements (headless)
moses loop watch <repo> [--in-place] [--max-iterations N]  # launch + live TUI dashboard (detached)
moses loop watch --worktree <wt> --attach                  # attach to a running campaign (view only)
moses loop watch --demo                                     # dashboard against a fake campaign
moses loop stop --worktree <wt>     # stop a detached campaign
moses loop check --worktree <wt>    # validate campaign audit trail
moses loop status --worktree <wt>   # progress summary
```

Configuration lives in the judged repository: a `[tool.moses]` table in
`pyproject.toml` (or a `moses.toml`), found by walking up from the judged path.

```toml
[tool.moses]
tests = ["tests"]          # where the tests are; without it, a name guess
exclude = ["scripts"]
disable = [28]

[tool.moses.rules.C11]
statement_budget = 40      # any rule's Budget, type-checked
```

A misspelt key is an error naming the key and the file. Inside git, only
files git lists are judged; numbered migrations, vendored trees and generated
files are left out (the generated ones are listed in the Verdict).

The dashboard needs the optional `tui` extra: `uv sync --extra tui` (or `pip install 'moses[tui]'`).

Exit codes: `0` for grades A/B/C, `1` for D/E, `2` for F, or when nothing could be measured (no Score).

## The Commandments and the seven Tablets

33 Commandments are implemented (1–18, 20–34); #19 is planned. Every one runs
unless disabled, except #20 (mutation testing), which runs only with `--deep`.
Each belongs to one Tablet:

| Tablet | Commandments |
|--------|--------------|
| Complexity | 11, 12, 13, 14, 31 |
| Duplication | 3, 4, 16, 17 |
| ErrorHandling | 6, 18, 32 |
| ModuleDesign | 1, 2, 8, 21, 22, 28, 29, 30 |
| Clarity | 5, 9, 10, 15, 23, 24, 25, 27 |
| Hygiene | 7, 33, 34 |
| Tests | 19 (planned), 20 (`--deep`), 26 |

See [`docs/commandments.md`](docs/commandments.md) for what each flags, its reasons, Spans and Budgets. Per-rule briefs in [`docs/commandments/NN-*.md`](docs/commandments/).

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
3. **Verifies** the change improved the Score, didn't raise Violations, and kept every measured Commandment measured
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
  ├── engine.py              # runs the Tablets, the Score (mean of Tablets), Hotspots
  ├── tablets.py             # the seven Tablets and their FlaggedShare
  ├── normalisation.py       # FlaggedShare -> score, against the Benchmark
  ├── commandments/          # one detector per Commandment (33 of 34)
  ├── loader.py              # load codebase, ignore vendored dirs
  ├── config.py              # enabled/disabled Commandments, excludes, deep mode
  ├── cli.py                 # judge/prompt/loop commands
  ├── loop_runner.py         # loop_init/run/spawn/check/status
  ├── loop_watch.py          # pure CampaignState reader for the dashboard
  ├── loop_tui.py            # Textual live dashboard (moses loop watch)
  ├── models.py              # SourceFile, Codebase, Verdict, etc.
  ├── report/                # terminal + HTML rendering
  ├── loop_template/         # prompt.md, ralph.sh, check_invariants.py
  └── data/                  # benchmark.json, commandment_prompts.toml
tests/
  ├── unit/                  # rule, engine, config, reader + TUI tests
  └── integration/           # CLI, loop, harness, watch, spawn tests
docs/
  ├── spec.md                # architecture & design
  ├── commandments.md        # rule reference
  ├── language.md            # canonical terminology
  ├── lessons.md             # build lessons & gotchas
  └── commandments/          # per-rule briefs (#1–#31)
evals/
  ├── benchmark/             # the 80-repository Benchmark: repos.toml, build.py, metrics.json
  ├── validity/              # the ValiditySuite (python -m evals.validity --gate)
  ├── corpus/                # AoC solution pairs read by the ValiditySuite
  ├── analyse_campaign.py    # summarise loop progress
  ├── build_history_stratum.py        # history stratum for the ValiditySuite
  └── build_per_iter_presentation.py  # render iteration report
```

`evals/corpus/comparison.*`, `moses_scores.json` and `calibrated_weights.json`
are historical: they record the retired Judge Comparison and Calibration of the
v2 score, and nothing reads them now.

```
```

## Scoring

Each Commandment's detector returns **Violations**, each spanning lines of one
file. For each Tablet:

1. **FlaggedShare** — the share of the source statements covered by the union of
   its Commandments' Spans (a statement flagged twice is charged once). The
   Complexity Tablet weighs functions by their size instead of counting statements.
2. **Tablet score** — the FlaggedShare normalised against the **Benchmark**, the
   distribution of that share over 80 open-source repositories
   (`src/moses/data/benchmark.json`, rebuilt by `python -m evals.benchmark.build`):
   the less of your code is flagged compared with them, the higher the score.

```
Score = mean of the measured Tablet scores (unweighted)
```

Each Commandment also gets its own score, the same Normalisation of its own
FlaggedShare; it is reported (and used by `moses prompt`), not added to the Score.
There are no weights. A Tablet is not measured only when none of its
Commandments could look at anything; a disabled Commandment has no row, and a
Tablet with no enabled Commandment is left out of the mean rather than counted
as 100. When no Tablet is measured there is no Score and no Grade (exit code 2).

The Verdict JSON (`--json`, `schema_version: 2`) has `score`, `grade`,
`tablets`, a flat `commandments` list, every Violation with its Fingerprint,
`hotspots`, `skipped_files`, `overview` and `meta` (tool version, Benchmark
signature, commit).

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
# Score 65.2/100  Grade B
```

`src/moses` on its own holds no tests, so its Tests Tablet scores 0: a
Codebase without tests is flagged whole, never left unmeasured.

## Tests

```bash
uv run pytest
# 956 passed
```

Unit tests cover every Commandment's detector, the Tablets and the Score, the Benchmark build, the ValiditySuite, config, models, and the dashboard reader/render helpers. Integration tests cover CLI (judge, prompt, JSON/HTML output) and the loop (init, run, spawn, watch, harness, status, check, invariant validation).

## Design Principles

1. **Pure scorer:** stdlib only; deterministic; no network calls
2. **Per-rule isolation:** each rule wrapped in try/except; failures become `status="error"` and never abort the run
3. **Honest audit trail:** the loop records only unprompted, monotonic improvements
4. **Opt-in complexity:** mutation testing (#20) requires `--deep` and an installed `mutmut`; disabled rules never inflate the Score
5. **Reproducible:** same source → same Score, same Verdict JSON

## Docs & Resources

- [`docs/spec.md`](docs/spec.md) — full specification
- [`docs/commandments.md`](docs/commandments.md) — every Commandment: Tablet, what it flags, Spans, Budgets
- [`docs/language.md`](docs/language.md) — canonical terminology
- [`docs/lessons.md`](docs/lessons.md) — build lessons, gotchas, design decisions
- [`docs/commandments/NN-*.md`](docs/commandments/) — per-Commandment briefs (#1–#31)

## Author

Built as a code quality oracle inspired by Ousterhout, Martin, McConnell, and the GoF. Implemented with Python and AST analysis.

---

**Status:** 33 of 34 Commandments implemented (#19 remains planned), in seven Tablets scored against an 80-repository Benchmark. `src/moses` judged on its own: Grade B (65.2). Autonomous campaigns with a live terminal dashboard.
