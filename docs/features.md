# Features

What a user can do with Moses after the Score v3 iteration
(`docs/plans/2026-12-11-score-v3-tablets-design.md`). Items marked *planned*
are designed but not yet built; unmarked items exist today.

## Judging

### Judge a codebase

Point Moses at a Python source tree and get a **Verdict**: a **Score** in
[0, 100], a **Grade**, a score per **Tablet**, and every located
**Violation**. Deterministic; no LLM and no network.

**API surface:**
- `moses judge <path>` — judge a tree from the command line
- `moses.judge(path, config=None)` — the same from Python *(planned; today `moses.engine.run`)*

### Read the Verdict by Tablet

See where a codebase stands on each **Tablet** relative to the **Benchmark**
(50 is the median Benchmark repository), which **Commandments** drive each
Tablet, and each Violation's file, **Span** and reason. *(Tablets planned;
today the Verdict lists per-Commandment scores.)*

**API surface:**
- terminal report — default output of `moses judge`
- `--json <file>` — machine-readable Verdict (schema version 2 *planned*)
- `--html <file>` — standalone HTML report

### Find Hotspots

Get the files that contribute most to the flagged code, ranked, with the
Tablets each one hits.

**API surface:**
- `hotspots` in the Verdict; "Hotspots" table in the terminal and HTML reports

### Compare two Verdicts *(planned)*

Given a Verdict from before a change and one from after, see which
Violations are new, which were fixed and which persist — matched by
**Fingerprint**, so moved lines are not reported as new — plus per-Tablet
movement and whether the two Verdicts are comparable at all.

**API surface:**
- `moses compare <before.json> <after.json>` — exits 1 when Violations are new or a Tablet got worse
- `moses.compare(before, after)` — returns a **Delta**

### Fail under a threshold *(planned)*

Make a judge run fail when the Score is below a chosen floor.

**API surface:**
- `moses judge <path> --fail-under N`

### Deep mode

Opt in to mutation testing of the judged project; it never runs otherwise.

**API surface:**
- `moses judge <path> --deep`

## Configuring a repository

### Discovered configuration *(planned)*

Keep Moses' settings for a repository in the repository: source roots, test
paths, excludes and disabled Commandments. Moses finds the file by walking up
from the judged path. Unknown keys are errors.

**API surface:**
- `[tool.moses]` in `pyproject.toml`, or `moses.toml`
- `moses judge --config <file>` — override discovery
- `--disable N`, `--exclude <glob>` — one-off overrides

### Suppress a Violation *(planned)*

Mark a Violation you disagree with. It stops counting towards the Score but
stays in the Verdict and in the strict Score, so suppressions are visible.

**API surface:**
- `# moses: ignore[C30]` on or above the Violation's first line

### Override Budgets *(planned)*

Change the **Budget** a Commandment applies — for example the cognitive
complexity allowed per function — for one repository.

**API surface:**
- `[tool.moses.rules.CNN]` tables

## Understanding the Commandments

### Read a refactoring brief

Get the curated brief for one Commandment: what it measures, why, the ideal
and smell shapes, anti-patterns and how to fix a Violation.

**API surface:**
- `moses prompt <N>`
- `docs/commandments/NN-*.md`

## The Loop (experimental)

Experimental on repositories other than Moses: the Loop does not run the
project's tests as an acceptance gate.

### Run an improvement Campaign

Let a coding agent make one change per **Iteration**; Moses keeps a change
only if the Score did not drop, Violations did not rise and the
**MeasuredSet** did not shrink, and reverts it otherwise.

**API surface:**
- `moses loop init <repo> [--in-place]` — create the worktree and record the baseline
- `moses loop run --worktree <wt>` — run headless
- `moses loop stop --worktree <wt>` — end a detached Campaign

### Watch a Campaign live

Follow a running Campaign in a terminal **Dashboard**: the in-flight
Iteration, the Score trajectory, per-Commandment movement, the log, each
Iteration's diff, and a completion summary.

**API surface:**
- `moses loop watch <repo>` — launch and watch
- `moses loop watch --worktree <wt> --attach` — view a running Campaign
- `moses loop watch --demo` — scripted fake Campaign, no engine needed

### Audit a Campaign

Check that the recorded trail matches git history and get a terse progress
summary.

**API surface:**
- `moses loop check --worktree <wt>`
- `moses loop status --worktree <wt>`

## Evidence (for maintainers)

### Build the Benchmark *(planned)*

Fetch the pinned open-source repositories, score them, and regenerate the
quantile table that **Normalisation** uses.

**API surface:**
- `evals/benchmark/repos.toml` — the pinned list
- `python -m evals.benchmark.build`

### Run the ValiditySuite *(planned)*

Check that the Score is spread across the Benchmark, beats a plain-LOC
baseline, is invariant to reformatting and helper splitting, responds to
injected smells, respects framework idioms, and agrees with `scb-check`.

**API surface:**
- `python -m evals.validity` — writes `evals/validity/report.md`
- fixture-only checks run under `pytest`

### Score the Corpus

Score the known-quality-tier solutions and lay Moses' Score beside the
historical **Judge** scores.

**API surface:**
- `evals/corpus_score.py`, `evals/corpus_report.py`
- `evals/analyse_campaign.py` — summarise a Campaign
