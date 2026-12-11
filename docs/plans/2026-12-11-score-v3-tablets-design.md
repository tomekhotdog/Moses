# Score v3 — Tablets, Benchmark, Validity Suite, and the Judge Primitive: Design

Approved 2026-12-11.

## Research

Full findings: [`2026-12-11-pilot-readiness-research.md`](2026-12-11-pilot-readiness-research.md).
What drives this design:

- **The Score does not separate real codebases.** requests, httpx, flask,
  fastapi, django and Moses itself all land between 70.9 and 81.8. Twelve of
  28 scored **Commandments** read ~100 on every repository, including #12
  (18% of the Score); #16 reads 0 on nearly all. Movement comes from the rules
  the audit found most fragile (#30 scores flask 2/100).
- **Means dilute.** fastapi's package scores 72.4; its repo root, with 1,100
  documentation example files, scores 80.0.
- **The same defect is charged several times.** A long branchy function is
  charged by #11, #12, #14 and #31.
- **Calibration against the Judge showed no held-out gain** (0.816 → 0.816),
  on a Corpus that exercises none of the architecture, testing or hygiene
  rules, with a single unrecorded LLM judge.
- **SlopCodeBench (Orlanski et al., arXiv 2603.24755)** supplies two metric
  shapes that do separate populations — agent code 0.68 / 0.44 against
  0.34 / 0.19 for 473 human repositories: *erosion*, the share of
  `CC·√SLOC` mass in functions with CC > 10, and *verbosity*, the share of
  lines covered by the union of slop-rule hits and clones.
- **Horthy and the evaluation literature** warn that such scores are easy to
  reward-hack (helper splitting above all), that a score must beat plain LOC
  to mean anything, and that a single LLM judge is the weakest ground truth.
  The recommended delivery is a regression gate against a baseline.
- **Benchmark-derived thresholds** (Alves, Ypma, Visser, ICSM 2010) are the
  established way to set budgets without opinion.

## Problem Statement

The owner wants to try Moses on company repositories — Python services and
internal libraries — starting with a read-only judge run that later uses
(a CI ratchet, an agent hook, the Loop) can build on. Today the Score would
not survive first contact: it is compressed, padded with constant rules,
charges the same defect repeatedly, misfires on framework idioms, and its
only supporting evidence is a calibration that changed nothing. The judge
also lacks what a primitive needs: a documented API, discovered
configuration, stable violation identities, and honest reporting of what it
skipped.

## Solution

Keep every Commandment as a detector of located **Violations**; replace the
scoring layer above them.

1. **One metric shape — FlaggedShare.** Each Violation names a **Span** of
   code. A **Tablet** groups Commandments; its metric is the share of its
   population covered by the union of its Commandments' Spans. Overlap is
   charged once by construction.
2. **Normalisation against a Benchmark.** A Tablet's score is the position
   of its FlaggedShare in the distribution over a pinned set of open-source
   repositories. 50 means "the median Benchmark repository".
3. **Score = plain mean of measured Tablets.** Weights, γ and the weight
   optimiser are removed.
4. **A ValiditySuite is the acceptance test**, replacing Judge calibration.
5. **`moses.judge()` and `moses.compare()` are the documented primitive.**

Rejected: depending on `scb-check` (adds tree-sitter and an ast-grep binary,
breaks the stdlib-plus-radon invariant, licence unresolved); a clean-slate
engine (discards briefs and tests for no evidential gain).

## User Stories

1. As the owner, I want to judge a work repository I have never run Moses on
   and get a Verdict whose numbers I can defend to colleagues.
2. As a reader of the report, I want each Tablet score to tell me where the
   repository stands against known open-source projects.
3. As the owner, I want framework idioms (Django `Meta`, pydantic `Config`,
   routers, pytest classes) not to be reported as design violations.
4. As a script author, I want `moses.judge(path)` and `moses.compare(a, b)`
   so that a ratchet, a hook or the Loop can be built on them.
5. As a maintainer, I want to suppress a Violation I disagree with, and have
   the suppression counted rather than hidden.
6. As the owner, I want evidence that the Score beats a plain-LOC baseline,
   resists helper splitting, and agrees with an independent slop metric.
7. As a newcomer, I want a guide that takes me from install to a compared
   before/after Verdict on an unfamiliar repository.

## Implementation Decisions

### Scoring model

- **Violation.** A typed record replacing free-form dicts: Commandment
  number, reason tag, file, Span (`line`–`end_line`), enclosing symbol,
  optional weight, **Fingerprint**, suppressed flag. Rules return every
  Violation; truncation happens only when rendering.
- **Fingerprint.** Hash of (Commandment, reason, relative path, enclosing
  symbol, ordinal among identical keys). Stable across line shifts; changes
  when code moves between files or symbols.
- **Span rule.** The Span is the unit the detector judges: a line for a
  pattern, the function for an over-budget function, the class for a class
  smell, the module for a dependency smell.
- **FlaggedShare.** Flagged non-blank lines over population non-blank lines.
  Complexity alone weights by function mass `CC·√SLOC` over all functions,
  so it stays comparable with SlopCodeBench erosion.
- **Populations.** Source Tablets see non-test files only. The Tests Tablet
  sees test files and flags source modules that no test imports. Adding
  tests can never dilute a source Tablet; a codebase with no tests has every
  module flagged and scores 0 on Tests (design invariant 6 holds).
- **Mean-based rules become per-unit budgets.** #2, #5, #13, #22, #23, #24,
  #27 and #1 flag the units that exceed a **Budget** instead of averaging.
- **Normalisation.** `data/benchmark.json` stores, per Tablet and per
  Commandment, the Benchmark quantiles of FlaggedShare. The score is
  piecewise linear: 100 at share 0, 95 at the best Benchmark repository, 5 at
  the worst, 0 at share 1. Monotone and continuous, with a gradient
  everywhere.
- **Score.** Unweighted mean of measured Tablet scores. A Tablet is
  `not_measured` only when all its Commandments are. Grade thresholds are
  unchanged. `strict_score` is the same computation counting suppressed
  Violations.
- **Commandment-level score** is kept (Benchmark position of its own
  FlaggedShare) for reports, `moses prompt` targeting, and the Dashboard.
- **Hotspots** rank files by their contribution to Tablet FlaggedShares.

### Tablets

| Tablet | Commandments |
|---|---|
| Complexity | #11, #12, #13, #14, #31 |
| Duplication | #16 (rebuilt), #3, #4 (now scored), #17 |
| ErrorHandling | #18 (broadened to swallowed failures), #6 (reworked), #32 defensive noise |
| ModuleDesign | #1, #2, #8, #21, #22, #28, #29, #30 |
| Clarity | #5, #9, #10, #15, #23, #24, #25, #27 |
| Hygiene | #7, #33 dead code, #34 comments earn their place |
| Tests | #26, #19 (planned), #20 (`--deep`) |

No Commandment is retired: the union makes overlap harmless. New numbers
32–34 are minted because slots 1–31 have all been measured.

### Detector changes

- **#16** becomes clone detection over normalised AST subtrees (identifiers
  and literals abstracted, statements of at least a minimum size), replacing
  the 50-token window.
- **#12** adopts SonarSource increments (`elif` and `else` flat +1,
  ternaries, boolean sequences) and **folds single-use private helpers into
  their caller** before applying the Budget, so helper splitting gains
  nothing.
- **#18** also flags handlers that only log, or return a literal, and broad
  `except Exception` without re-raise.
- **#6** stops charging guard clauses; it flags mixed `None`/value returns
  and wide raise surfaces only.
- **#25** exempts named-constant assignments, default arguments on
  framework field constructors, and common literals in `range`/slices.
- **#30, #21, #29** skip nested configuration classes, test classes and
  framework base-class idioms; class matching becomes module-qualified.
- **#7** `import_side_effect` ignores registration calls on module-level
  objects; `unused_import` honours `__all__`.
- **#8** resolves module names against detected source roots (`src/`
  layout) and ignores `TYPE_CHECKING` imports.
- **#27** flags unannotated public parameters instead of skipping them.
- **#32 Defensive noise**: three or more `try` blocks in one function;
  `.get(k, {}).get(…)` chains; `isinstance` ladders.
- **#33 Dead code**: unreferenced private functions and classes, statements
  after `return`/`raise`, parameters never read (overrides and abstract
  methods exempt).
- **#34 Comments earn their place**: comments restating the next statement,
  section banners, TODO/FIXME debris, unexplained `# noqa` and
  `# type: ignore`.

### Benchmark

- `evals/benchmark/repos.toml` pins 60–100 repositories by commit:
  name, URL, SHA, kind (service, library, tool), star tier, source paths.
  Services are over-represented because the pilot repositories are services.
- `evals/benchmark/build.py` fetches (gitignored cache), scores, and writes
  `evals/benchmark/metrics.json` (checked in) and
  `src/moses/data/benchmark.json` (shipped).
- **Budgets** are proposed from the pooled per-unit distribution (Alves:
  LOC-weighted upper percentiles) and then fixed as `RuleConfig` defaults.
- `benchmark.json` records a signature of the detector sources and
  `RuleConfig` defaults. A test fails when the signature is stale, so a
  detector change cannot ship against old quantiles.

### ValiditySuite

`evals/validity/`, run with `python -m evals.validity`, writing a report
with a pass/fail line per criterion. Fixture-only checks also run under
pytest.

| Criterion | Pass condition |
|---|---|
| Spread | No Commandment fires in under 5% or over 95% of Benchmark repositories; each Tablet score has an inter-quartile range of at least 30 points. |
| Beats size | On within-question AoC tier pairs (clean vs primitive), Score pairwise accuracy exceeds a LOC-only baseline, and Score still orders the tiers after controlling for LOC. |
| Reformat invariance | `ast.unparse` round-trips and blank-line changes leave every FlaggedShare within 1%. |
| Helper-split invariance | Extracting a single-use private helper from an over-budget function does not improve Complexity. |
| Injection | Injecting a clone, a swallowed failure, dead code or a narration comment lowers its own Tablet and moves no other Tablet by more than 1 point. |
| Idioms | Framework idiom fixtures produce no ModuleDesign Violations. |
| Convergent | Across the Benchmark, Spearman ≥ 0.6 between Complexity FlaggedShare and `scb-check` erosion, and between Duplication's clone share and `scb-check` clone ratio. |
| Dilution | Reported, not gated: Score of package vs repository root for repositories with large example trees. |

The suite is run first against the current Score to record which criteria
fail today.

### The primitive

- `moses.judge(path, config=None) -> Verdict` and
  `moses.compare(before, after) -> Delta`; `Verdict.from_dict` loads a saved
  Verdict. `__init__` exports these plus `Config`.
- **Delta**: new, fixed and persisting Violations by Fingerprint; per-Tablet
  movement; population change; and `comparable` with reasons (different
  Moses version, Benchmark, enabled set or scope).
- **CLI**: `moses judge PATH [--json F] [--html F] [--fail-under N]` exits 0
  unless `--fail-under` is breached; `moses compare BEFORE AFTER` exits 1
  when Violations are new or a Tablet is worse. Grade-based exit codes are
  removed: they collided with usage errors and encoded an absolute gate.
- **Config**: `[tool.moses]` in `pyproject.toml` or `moses.toml`, discovered
  upward from the judged path. Keys: `source`, `tests`, `exclude`,
  `disable`, per-rule `RuleConfig` overrides, optional Tablet weights.
  Unknown keys are errors. YAML config is removed.
- **Suppression**: `# moses: ignore[C30]` on or above the first line of a
  Violation. Suppressed Violations stay in the Verdict, flagged.
- **Discovery**: inside a git repository, tracked and unignored files only.
  Default excludes gain migrations, vendored trees and generated files.
  Files skipped for syntax or encoding errors are listed in the Verdict.
- **Verdict schema version 2**: adds `tablets`, typed violations,
  `strict_score`, `skipped_files`; drops `weight`.
- **Performance**: one parse and one structural index per file, shared by
  all Commandments. Target: the django package in under 60 s (95 s today).

### Deep module opportunities

- **`CodeIndex`** per SourceFile: functions, classes, imports and comments
  with spans, computed once. Detectors query it instead of re-walking.
- **`Normalisation`**: one function from FlaggedShare to score, hiding the
  quantile table. No per-rule curves remain.
- **`compare`**: hides Fingerprint matching and comparability checks behind
  one call that the ratchet, hook and Loop will all use.

### Loop holding fixes

The Loop is not rebuilt in this iteration but must not be dangerous:
`MOSES_BIN` and the checker run under `sys.executable`; `init` adds the
state directory to `.git/info/exclude`; `--in-place` refuses a dirty tree.
The Loop keeps reading `score`, violation counts and the MeasuredSet from
schema 2. README marks it experimental for foreign repositories.

### Trade-offs accepted

- Scores are not comparable with v2; old Campaigns and `comparison.json`
  become historical.
- The Score depends on Benchmark composition. Mitigated by pinning,
  publishing the list, and the staleness signature.
- Helper folding encodes the Ousterhout view over the Clean Code view.
- FlaggedShare is a ratio and can still be diluted by adding clean code;
  `compare` reports absolute flagged mass and population change.

## Testing Decisions

- **ValiditySuite fixture checks under pytest**: metamorphic transforms,
  injection, idioms. These encode why the Score is trustworthy, and fail if
  scoring logic regresses.
- **Normalisation properties**: monotone, continuous, 100 at 0, 0 at 1.
- **Union semantics**: overlapping Spans from two Commandments are charged
  once; a suppressed Violation leaves `score` and lowers `strict_score`.
- **Per-Commandment tests** are rewritten around Violations and Spans; the
  existing adversarial gaming pins are kept and extended with helper
  splitting and test-file dilution.
- **`compare`**: line shifts do not create new Violations; a changed enabled
  set is reported as not comparable.
- **Config**: discovery, override of a `RuleConfig` knob, unknown key error.
- **End to end**: an integration test judges a small service-shaped fixture,
  applies a change, and compares.
- Prior art: `tests/unit/test_adversarial_gaming.py`,
  `tests/unit/test_c30_pattern_parsimony.py`, `tests/integration/test_cli.py`.

## Out of Scope

- CI ratchet command, changed-files mode, SARIF and annotations.
- Claude Code hook plugin and skill.
- Rebuilding the Loop on `compare` with a project-test gate.
- LLM Judge v2 and human labels.
- Languages other than Python.
- Implementing #19; changing #20.
