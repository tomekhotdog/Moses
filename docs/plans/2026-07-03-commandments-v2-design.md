# Commandments v2 Design

## Research

Full blast-radius mapping was performed across three research passes (engine,
config, evals, loop, docs). Load-bearing findings:

- **7/8/26 are metadata-only today**: no rule modules, absent from
  `ALL_COMMANDMENTS`, `MVP_COMMANDMENTS`, `HINTS`, and `commandment_prompts.yaml`.
  They exist in `DESCRIPTIONS` (descriptions.py:17,18,36), `WEIGHTS` (config.py:20,21,39 —
  values 2/3/3), `calibrated_weights.json`, per-number briefs under
  `docs/commandments/`, and prose counts in README/spec/language.md.
- **They were never measured**, so no historical verdict, campaign ledger, or
  `measured_rules` list ever contained them as live entries — slot reuse changes
  no historical data's meaning, and the loop's measured-set invariant
  (`measured_after ⊇ measured_before`) treats newly-measured numbers as growth,
  which is permitted.
- **The engine iterates `sorted(DESCRIPTIONS.keys())`** (engine.py:113), not the
  registry; `WEIGHTS`-only numbers are inert; `DESCRIPTIONS`-only numbers score
  with weight 0. No keyset-consistency check exists (DESCRIPTIONS vs WEIGHTS vs
  registry) — v2 adds one as a test.
- **`engine.run` already accepts directories** (loader.py handles file-or-tree);
  the single-file corpus assumption lives in exactly two lines of
  `corpus_score.py` (`qdir.glob("*.py")` and `solutions[sol.name]`).
  `judgements.json` is keyed by bare `sol.name`, which generalizes to directory
  names unchanged. `splits.json` is already question-granular.
- **Score continuity breaks on mid-campaign upgrades**: `validate` requires
  iteration N's `score_before` == N−1's `score_after` (±0.01); any weight/rule
  change between iterations fails it. Campaigns must pin a Moses version.
- **Reusable machinery**: `SourceFile.is_test` (models.py:30), C27's public
  `classify_annotation` (c27:110), C30's `_is_abstraction` + contract_names
  set (c30:81,105), per-file import collection patterns in C2/C22. No cross-file
  import graph exists anywhere. Convention: commandment modules import only from
  `_ast_helpers` + models.
- Incidental staleness found: `docs/commandments.md` has drifted weights and an
  MVP list missing 27/30; README says "21 of 31" in one place; `ALL_NUMBERS`
  (descriptions.py:53) and C24's `aug_only` are dead code.

## Problem Statement

A Fable-level review of the rubric found the biggest holes in Moses' worldview:
a codebase with **zero tests can score an A**; nothing examines the **dependency
graph** (cycles, layering, god modules); error-handling scoring stops at
"handler not empty"; and several practical hygiene axes (docstrings, resource
safety, import-time effects, dead code, dangerous constructs) are unmeasured.
Meanwhile Commandments 7, 8, 26 are permanently unimplementable as specified
(they require semantic judgment, which the deterministic oracle cannot do) and
occupy rubric slots.

## Solution

Reuse the three vacated slots with each new rule as the *measurable heir* of
its predecessor, keep the "31 Commandments" identity and the existing weight
table intact, and implement the remaining mechanically-feasible placeholders.

User decisions (interview, 2026-07-03):
1. **Numbering**: reuse slots 7/8/26 (dense 1–31 preserved).
2. **Rollout**: straight into `MVP_COMMANDMENTS` at the slots' existing weights
   (7:2, 8:3, 26:3); newly-implemented 9/10/28 likewise at 3/2/3. `WEIGHTS`
   unchanged, still sums to 100. MVP grows 23 → 29 (all but 4 and 19).
3. **Corpus stratum**: synthetic multi-file projects + Moses-at-historical-tags.

## The six rules

### #7 Code Hygiene *(was: Comment where complexity demands it)*
One rule, C30-style `reason`-tagged violations; metric = violations per kLOC,
single slope:
- `missing_docstring` — public function/class (non-test) without a docstring.
- `resource_unsafe` — `open()` / lock `.acquire()` outside a `with`.
- `import_side_effect` — module-level statements beyond defs/classes, imports,
  constant/`__all__` assignments, `if __name__ == "__main__"` guards, and
  TYPE_CHECKING blocks.
- `unused_import` — imported name never referenced in the file.
- `dangerous_construct` — `eval`/`exec`, mutable default argument,
  `subprocess(..., shell=True)`.

### #8 Dependency Architecture *(was: Strategic over tactical)*
First cross-file analysis. New shared helper module (`_import_graph.py` beside
`_ast_helpers.py` — the "import only from _ast_helpers + models" convention is
amended to "from helper modules + models"): resolves absolute and relative
imports to in-codebase modules, builds a directed graph. Signals: cycles
(Tarjan SCCs > 1 node → one violation per cycle listing members), fan-out
beyond budget, god modules (fan-in + fan-out outlier). Metric: fraction of
modules implicated. **`not_measured` when the codebase has ≤ 1 module.**

### #26 Test Health *(was: Validate at boundaries)*
- Ratio signal: test non-blank LOC / source non-blank LOC on a saturating curve
  (0 → score 0, ratio ≥ `full_credit_ratio` (default 0.5) → 100).
- Assertion density: mean asserts per test function; penalizes assert-free tests.
- **Zero tests is `measured` with score 0, never `not_measured`** — the entire
  point is that missing tests must drag the Score.
- AoC corpus effect: uniform 0 across all solutions in a question → Spearman
  ranks unchanged.
- Documented interaction: loop campaigns with `--target-path src/` exclude
  `tests/` and would pin #26 at an unimprovable 0 — campaign docs recommend
  `--target-path .`. Changing the loop default is out of scope.

### #9 Meaningful Names
Deterministic subset only: single-character names with live range > threshold
lines (idiomatic loop/comprehension vars exempt), public functions/classes with
names < 3 chars. Metric: violations per kLOC.

### #10 One Name per Concept
Synonym-prefix clusters (`get_/fetch_/retrieve_`, `create_/make_/build_`,
`delete_/remove_/del_`, `find_/search_/lookup_`, …): violation when ≥ 2
synonyms of one cluster coexist on the public surface. Metric: mixed clusters /
clusters present.

### #28 Program to Interfaces
Reuses `classify_annotation` (C27) + contract detection (C30, promoted to the
shared helper). Flags parameters annotated with a *concrete in-codebase
behavior class* (≥ 2 non-dunder methods, not a contract, not a data Concept —
`Order`-style TinyTypes stay rewarded). **`not_measured` when the codebase
defines no contracts** (the rule judges use of interfaces you have, not their
absence — C30 owns that judgment).

## Corpus stratum

New root `evals/corpus/projects/`; a solution is a **subdirectory** scored as
one unit. `corpus_score.py` discovery: if a question dir contains solution
subdirectories, call `run(subdir)` and key by directory name; else the existing
flat `*.py` glob. `judgements.json`/`comparison`/`splits` conventions carry
over unchanged (directory name replaces filename as the key string).

Content: synthetic triads (`clean/`, `mid/`, `primitive/` — small multi-file
packages varying test presence, import structure, hygiene) authored like the
existing `synth_*` files; plus Moses itself at 3–4 historical tags, generated
on demand by `evals/build_history_stratum.py` (`git archive` into gitignored
dirs; judgements checked in, keyed by tag). Recalibration is a follow-up phase
after the stratum is judged.

## Implementation Decisions

- Weight table untouched; sum-to-100 assert untouched; no renormalization.
- `descriptions.py`: three entries renamed in place; source attributions updated
  (e.g. #26 → "testing canon; Beck").
- Docs sweep: rewrite briefs 07/08/26, regenerate `docs/commandments.md` fixing
  its pre-existing drift, README counts 24→30 implemented / 29 in MVP, HINTS +
  `commandment_prompts.yaml` entries for all six.
- New keyset-consistency test: `DESCRIPTIONS.keys() ⊇ {c.number for c in
  ALL_COMMANDMENTS}` and `WEIGHTS.keys() == DESCRIPTIONS.keys()`.
- `[decision]` entries: slot reuse rationale; version-pinned campaigns (score
  continuity breaks across upgrades).
- Opportunistic dead-code cleanup where already editing: `ALL_NUMBERS`,
  C24's `aug_only`.
- `calibrated_weights.json` left as a stale optimizer snapshot (regenerated on
  next `--optimize`).

## Testing Decisions

- Per-rule bespoke red-green snippet tests in the established
  `test_c30_pattern_parsimony.py` style; violations asserted by `reason` tag.
- Adversarial pins in `test_adversarial_gaming.py`: #26 always measures (can't
  be dropped from the denominator); #8 cycles detected through relative
  imports; #7 dangerous constructs not hidden by aliasing (`from subprocess
  import run as r` — best-effort, documented limits).
- Graceful-degradation gates each pinned: #8 single-module → not_measured,
  #26 zero-tests → measured 0, #28 no-contracts → not_measured.
- Corpus e2e: old stratum re-scored; per-question *rankings* asserted stable
  (absolute scores shift by design); new stratum scoring exercised on one
  synthetic triad in tests.

## Out of Scope

- C19 (test isolation) — stays planned; may later fold into #26.
- Structural (non-nominal) Protocol implementer detection.
- C27 NewType-spam guard.
- Changing `moses loop init` default `--target-path`.
- The `.moses/` gitignore fix in `loop_init` (recommended, tracked separately).
- Running the recalibration optimizer (follow-up phase after stratum judging).
