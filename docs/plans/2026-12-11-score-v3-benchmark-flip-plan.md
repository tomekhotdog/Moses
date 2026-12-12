# Score v3 — the Benchmark and the switch (plan 3) Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use tomek-superpowers:build to implement this plan task-by-task.

**Goal:** Moses' Score becomes the v3 Score: the mean of the seven **Tablet**
scores, each normalised against a **Benchmark** of 60–100 pinned repositories,
with every **Budget** proposed from that Benchmark. The v2 machinery
(`evaluate`, Weights, γ, `calibrate.py`) is removed.
**Architecture:** `evals/benchmark/build.py` judges every pinned repository,
stores per-repository FlaggedShares (checked in) and per-unit values
(cached), and proposes Budgets; the Budgets are then fixed as `RuleConfig`
defaults and the Benchmark is rebuilt. `engine.run` computes the Score from
`judge_tablets`; the Verdict moves to schema version 2.
**Tech Stack:** Python 3.12, `ast`, pytest, git (to fetch pinned public
repositories).
**Design:** `docs/plans/2026-12-11-score-v3-tablets-design.md`
**Inputs:** the Findings of plans 1, 2a, 2b and 2c.

## Decisions taken in this plan

- **Order: Budgets before the switch.** The Score is switched only once every
  Budget has been proposed from the full Benchmark and fixed, and the
  Benchmark rebuilt with them. Switching first would ship quantiles of
  provisional Budgets.
- **Budgets from the pooled distribution, statement-weighted** (Alves et al.,
  "Deriving metric thresholds from benchmark data"): for a per-function
  measure, the value below which 80% (or 90%, per rule, chosen in Task 4 and
  recorded) of all statements of the Benchmark sit. A Budget is a round
  number near the proposal; each is recorded in `docs/lessons.md` with the
  proposal and the share it yields.
- **What is not derived from the Benchmark stays a decision**, recorded as
  such: exemptions, reason definitions, Spans.
- **The Benchmark is weighted to services.** At least 40% `kind = "service"`
  (web applications and backends written in Python, not frameworks), the
  rest libraries and tools; star tiers mixed so the Benchmark is not only
  famous code. Every entry pins a commit, a source path and test paths.
- **Checkouts stay untrusted data.** Fetched with `git` into the gitignored
  cache, parsed only; never installed, imported or executed.

---

### Task 1: The Benchmark list ✅
**Depends on:** plan 2c (repositories carry `tests` paths)

**Files:** `evals/benchmark/repos.toml`, `tests/unit/test_benchmark_build.py`

- Candidates gathered by a subagent from public sources (GitHub topics and
  awesome-lists for Python web services, Django/FastAPI/Flask applications,
  CLI tools, libraries), screened by the lead: Python ≥ 80% of the
  repository, an OSI licence, at least 5,000 source statements, not a fork,
  not a framework's own example tree, not generated code.
- Pin each with `git ls-remote <url> HEAD` on the day; record `kind`, `stars`
  tier (`<1k`, `1k–10k`, `>10k`), `path`, `tests`.
- 60–100 entries; at least 40% services. The five seed repositories stay.
- Test: every entry validates (https URL, 40-hex SHA, relative paths, kind in
  the allowed set), names are unique, the service share is at least 40%.

### Task 2: Build at scale, per-unit values persisted ✅
**Depends on:** Task 1

**Files:** `evals/benchmark/build.py`, `.gitignore`

- Fetch only what is missing (`git fetch --depth 1 origin <sha>` into the
  cache); a fetch failure skips the repository and is listed, it does not
  stop the build.
- Per repository, also write `evals/benchmark/.cache/units/<name>.json`
  (gitignored): per function its statements, cyclomatic and cognitive
  complexity (folded), parameters, nesting; per class its WMC; per module
  its depth; the inputs of every other Budget. This is what lets Budgets be
  re-derived without re-judging.
- Report run time per repository; the whole build must finish on a laptop
  (target: under 30 minutes for 100 repositories, else list the slow ones).

### Task 3: Budget proposals ✅
**Depends on:** Task 2

**Files:** Create `evals/benchmark/budgets.py`; Test `tests/unit/test_budgets.py`

- `python -m evals.benchmark.budgets` prints, for every Budget of every
  Commandment, the statement-weighted 70th, 80th and 90th percentile of the
  pooled per-unit values, the current default, and the FlaggedShare range
  across the Benchmark each would give.
- Unit-tested on synthetic unit files (weighting, percentiles, a rule with no
  units).

### Task 4: Fix the Budgets ✅
**Depends on:** Task 3

- The lead chooses each Budget from the proposals (default: the 80th
  percentile, rounded) and records it in the `RuleConfig` field comment and
  in `docs/lessons.md`. Rule: after the choice, the median Benchmark
  repository's Tablet shares sit mid-range, and the ValiditySuite gates
  still pass.
- **#31's Span** is decided here with the evidence rule (`docs/lessons.md`,
  "A Span covers the evidence of a smell"): the class statement, or the
  methods over their own Budget. Measured both ways.
- Rebuild the Benchmark with the fixed Budgets.

### Task 5: The staleness signature ✅
**Depends on:** none (can run parallel with Task 1)

**Files:** `evals/benchmark/build.py`, `src/moses/normalisation.py`; Test
`tests/unit/test_benchmark_signature.py`

- `benchmark.json` records a hash of the sources of every detector
  (`src/moses/commandments/*.py`, `tablets.py`) and of every `RuleConfig`
  default. A test recomputes it and fails, naming the rule, when it differs:
  a detector change cannot ship against old quantiles.

### Task 6: The switch ✅
**Depends on:** Task 4

**Files:** `src/moses/engine.py`, `models.py`, `config.py`,
`commandments/*` (remove `evaluate`), `report/terminal.py`, `report/html.py`,
`prompts.py`, `loop_runner.py`, `loop_watch.py`, `loop_tui.py`, `cli.py`;
delete `evals/calibrate.py` and the Weights and γ; `docs/commandments.md`,
`README.md`, `docs/spec.md`.

- Score = unweighted mean of measured Tablet scores; Grade thresholds
  unchanged. A Commandment's own score is its Normalisation against the
  Benchmark (reports, `moses prompt` targeting).
- Verdict schema version 2: `tablets`, typed Violations with Fingerprints,
  `skipped_files`; no `weight`. Readers of schema 1 (Loop, Dashboard) read
  `score`, violation counts and the MeasuredSet from schema 2.
- Every v2-only path is removed, not left dormant: `evaluate`, `WEIGHTS`,
  γ, `MVP_COMMANDMENTS`, `PREVIEW_COMMANDMENTS` (all rules are equal now),
  `calibrate.py`, the `"v3"` key.
- TDD: rewrite the engine tests around Tablets; keep every adversarial gaming
  pin (`tests/unit/test_adversarial_gaming.py`) and make each one hold under
  the v3 Score, or record the residual.
- `uv run moses judge` on Moses itself and on one checkout, by hand, and the
  HTML report opened and read.

### Task 7: Convergence with SlopCodeBench ✅
**Depends on:** Task 4. The user allowed running `uvx scb-check` on the
Benchmark checkouts on 2026-12-11.

`scb-check` 0.2.0: `uvx scb-check check <path> --output-format json` (run from
a scratch directory, never inside a checkout). Exit code 1 means findings,
not failure. Fields used: `erosion` (mass share of high-CC functions),
`cog_erosion`, `clone_loc / total_loc`. It also reads non-Python files (a
django `.js` file fails to parse with a warning). Early reading on the five
seed repositories, Tablet shares of 2026-12-11: Spearman 0.9 for Complexity
against `erosion`, 0.9 for Duplication against the clone ratio (n = 5,
indicative only).

- Run `scb-check` on every Benchmark checkout (static analysis only) and
  compute Spearman between the Complexity FlaggedShare and its erosion score,
  and between the Duplication share and its clone ratio. Criterion: ≥ 0.6.
  Reported in the ValiditySuite as Convergent.

### Task 8: The ValiditySuite gates ✅
**Depends on:** Tasks 4, 7

- Spread restated on share width (plan 1 finding): each Tablet's
  inter-quartile score range across the Benchmark ≥ 30 points; each
  Commandment's FlaggedShare spread reported.
- `python -m evals.validity --gate` exits non-zero when a gated criterion
  fails; Beats size, Spread and Convergent become gated once they pass on
  the full Benchmark.

### Task 9: Verify and report ✅
**Depends on:** all

- Full suite, ValiditySuite gated run, Benchmark rebuilt and signature fresh.
- Moses judged on itself before and after: the Score and the five worst
  Hotspots, written into the plan's verification section.

## Review
- [x] Code review requested (Tasks 6–8, d833816..5e824f3)
- [x] All feedback addressed: a test-file-rename residual pinned (closed by
  plan 4's declared tests); dead `jscpd_path`/`mutmut_path` removed; #20 runs
  mutmut on a temporary copy; CLI exit codes pinned; Loop init refuses a
  baseline with nothing measured; Convergent decides on its smallest gated
  comparison; the prompt brief counts what it lists; the demo diff speaks v3;
  the spec's Verdict example matches schema 2. Open: pinning `mutmut<3`
  needs a networked re-lock; #20 has not run against a real mutmut.
- [x] Final verification passed: 975 passed; `evals.validity --gate` exit 0;
  `uv lock --check` passes (277b348).

## Verification (2026-12-12)

- Full suite: 956 passed, 0 skipped. The suite also passes with `radon`
  blocked from import (it is no longer a dependency).
- `python -m evals.validity --gate`: exit 0. Helper-split 1.000 → 1.000,
  Reformat 0.000 over 107 files, Injection 8/8, Idioms 14/14, Spread (no
  Tablet under 20 statements of resolution), Convergent (Complexity vs
  erosion ρ 0.89, Duplication vs clone ratio 0.76, Complexity vs
  cog_erosion 0.87; n = 80). Beats size reported: 24/24 pairs, 3 decided.
- Detection unchanged by the switch: Tablets and Violations identical on
  requests, httpx, flask, fastapi, django and Moses (673, 640, 541, 1131,
  17615, 1163 Violations); all 80 rows of `metrics.json` identical; the
  signature is fresh.
- FlaggedShare across the 80 (min / q1 / median / q3 / max), Benchmark
  Budgets: Complexity .155/.436/.535/.663/.914 (provisional Budgets:
  .431/.724/.812/.871/.962), Clarity .067/.128/.150/.182/.332, Duplication
  .005/.017/.031/.050/.124, ErrorHandling .007/.031/.047/.068/.214, Hygiene
  .002/.006/.009/.015/.063, ModuleDesign .005/.043/.073/.096/.175, Tests
  .007/.128/.245/.429/.994.
- Moses judged on itself. Before (99d6a4d): v2 Score 80.1 A; the Tablets
  preview Complexity 3.4, Duplication 24.6, ErrorHandling 98.1, ModuleDesign
  98.0, Clarity 73.9, Hygiene 94.2, Tests 0 (mean 56.0). After: `src/moses`
  alone 65.2 B; `src/moses` with `tests` 78.0 B (Complexity 27.1,
  Duplication 90.8, ErrorHandling 92.5, ModuleDesign 84.5, Clarity 86.5,
  Hygiene 75.2, Tests 89.6). Worst Hotspots: `c26_test_health.py`,
  `_clones.py`, `c21_cohesive_classes.py`, `c07_code_hygiene.py`,
  `_class_index.py`.
- Build time: 43 minutes for the 80 at `--jobs 4` on an idle machine.

## Findings for plans 4 and 5

- Judging a package without its tests scores the Tests Tablet 0 (Moses:
  65.2 instead of 78.0). Plan 4's `[tool.moses] tests` must make the usual
  layouts (`src/pkg` + `tests/`) work, and the report must say when no tests
  were found.
- `moses prompt N` has no brief for #4, #19, #27, #30, #32–34 (plan 5).
- Moses' own Complexity is its weakest Tablet (27.1; #12 scores 9): a
  dogfooding target once the pilot path is done.
- Beats size cannot decide on 24 AoC pairs (3 decided); it needs a larger
  known-groups set before it can be gated.
- Hygiene's resolution is 21 statements at the smallest Benchmark
  repository: small repositories' Hygiene scores move by rank on a few
  Violations.
- The signature covers `commandments/*.py` and `tablets.py`, not
  `models.py` or `loader.py`: a change there (e.g. what counts as a test
  file) does not mark the table stale.
- `evals/benchmark/scb.py` excludes test files with patterns over absolute
  paths: the cache must not sit under a directory named `test` or `tests`.
- `--strict` and `--gate` overlap in `evals.validity`.

