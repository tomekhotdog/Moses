# The `compare` gate passes refactors that make nothing worse

**Goal:** `moses compare` (and `Delta.regressed`) stops failing changes that
made nothing worse, and says how close each module is to a Budget cliff, so
that a change a reviewer would take is not rejected by Moses.

**Evidence.**

*2026-12-12 walkthrough (Moses on itself):*

1. Iteration 1 deleted 27 clean statements. Duplication, ErrorHandling,
   ModuleDesign, Hygiene and Tests read as worse: their `flagged` was
   unchanged, but the population shrank, so the same flagged code became a
   larger share.
2. Iteration 2 merged two copies of an empty `except OSError: pass` in
   `loop_stop` into one `_signal_group` helper. The Fingerprint names the
   enclosing symbol, so the Delta reported two fixed and one new #18, and
   `compare` exited 1.

*2026-12-14 pilot (an AI-generated service repository, Moses before
`aee8ab9`):*

3. Splitting a large module into several fixed 42 Violations and failed with
   14 new: every one an old Violation re-fingerprinted in its new file.
   Making a helper private failed the same way (the symbol is in the
   Fingerprint).
4. Changes that fixed Violations and added none, or only deleted dead code,
   lowered the Score (by 0.03 to 0.17): Tablets are shares, and deleting
   clean statements raises every share.
5. One module sat exactly on #1's depth Budget, where one statement flips 14
   Violations; nothing showed it until a change crossed it.

No signed source changes; no Benchmark rebuild. Work package A of the pilot
triage; detector fixes (Budget cliffs, false positives, dead code) are
package B, a separate plan.

---

### Task 1: a Tablet is worse only when its score fell and its flagged amount grew ✅
**Depends on:** none

**Files:** `src/moses/compare.py` (`Delta.worse_tablets`), `tests/unit/test_compare.py`

- A Tablet is worse when its score fell at two decimals (as now) **and** its
  `flagged` grew (Complexity in FunctionMass, compared at two decimals).
  When either side lacks `flagged`, the score alone decides, as now.
- Why both: a score that fell with `flagged` unchanged or smaller is the
  population shrinking (deleted clean code), which is not a regression; a
  smell added in a codebase that grew enough to dilute it is caught by
  `new`, not here.
- Tests (each must fail on the current code where it says so):
  - deleting clean statements (same `flagged`, smaller population, lower
    score) is not worse — fails today;
  - adding flagged statements that lower the score is worse;
  - growing an already-flagged function's FunctionMass (no new Violation,
    Complexity `flagged` up, score down) is worse;
  - `flagged` missing on a side: the score alone decides.
- Docstrings of `worse_tablets`, `regressed`, and the CLI's `compare` help
  ("a Tablet's score is lower") say the new rule.

### Task 2: a Violation that moved is neither new nor fixed ✅
**Depends on:** Task 1

**Files:** `src/moses/compare.py` (`compare`, `Delta`), `src/moses/cli.py`
(`compare` help), `tests/unit/test_compare.py`, `tests/integration/test_cli.py`

- After Fingerprint matching, pair the unmatched `new` with the unmatched
  `fixed` of the same Commandment and reason, wherever they are:
  1. first within the same file, in line order;
  2. then across files, in (file, line) order.
  Each pair is a **Move** (before, after): it leaves `new` and `fixed` for a
  new field `moved: list[tuple[Violation, Violation]]`. So per (Commandment,
  reason) `new` keeps only the net increase, and `fixed` only the net
  decrease.
- Why by kind and not by place: a split, a move or a rename changes the file
  or the symbol the Fingerprint names, not the smell. Hashing the function
  body (the pilot's suggestion) fails on the split itself, which changes the
  body. Cost, accepted and pinned in Task 3: fixing one Violation and adding
  another of the same kind elsewhere reads as a Move. The swap leaves the
  count of that kind as it was; a Tablet that flags more is still worse
  (Task 1).
- `regressed` counts only the `new` that remain. `to_dict` gains
  `"moved": [{"before": …, "after": …}]` (additive). `render` prints
  `Moved: N` with `before -> after` locations, after Fixed.
- Suppressed Violations take no part in pairing (as today they are in no
  list but `suppressed`).
- Tests (each fails today where it says so):
  - iteration 2's case: two empty handlers in `loop_stop` become one in
    `_signal_group` → 1 moved, 1 fixed, 0 new, not regressed — fails today;
  - a renamed function's Violations read as moved — fails today;
  - a function moved to another file keeps its Violations as moved, not
    fixed + new — fails today;
  - a #18 fixed in one file and a #11 added in another → 1 fixed, 1 new,
    regressed (different kinds never pair);
  - two new and one fixed of the same kind → 1 moved, 1 new, regressed;
  - a same-file candidate is preferred over a cross-file one;
  - CLI: `compare` exits 0 on a move and prints `Moved: 1`.
- The module docstring's Fingerprint paragraph says what a Move is; the CLI
  help's exit-code text says "a Violation is new: one more of its kind than
  before".

### Task 3: pin the gaming routes the Loop's agents declined, and the swap ✅
**Depends on:** Task 2

**Files:** `tests/unit/test_adversarial_gaming.py`

Pin each as an accepted residual (asserting today's behaviour, with a
comment naming the route and why it is accepted), following how the file
pins residuals today (`# ACCEPTED RESIDUAL:` comment, `_is_a_known_residual`
test name):

- #18: `with contextlib.suppress(Exception): risky()` swallows every error
  and draws no #18 Violation, where `try: risky() / except Exception: pass`
  does. Detector fix is plan 5 (needs a Benchmark rebuild).
- #18 `returns_default`: an `except` that returns `float("-inf")` (a call)
  draws no Violation where one returning a literal default does. Same.
- compare: fixing a Violation in one place and adding one of the same kind
  elsewhere reads as a Move, and `compare` passes (Task 2's cost). Backstop:
  the kind's count did not grow; a Tablet that flags more is worse.

### Task 4: the Delta reports a HeldScore that only flagged amounts move ✅
**Depends on:** Task 2

**Files:** `src/moses/compare.py`, `src/moses/loop_template/prompt.md`,
`tests/unit/test_compare.py`

- **HeldScore**: the Score the "after" Verdict gets when each Tablet's
  `flagged` is divided by the "before" Verdict's population size, scored on
  the same Benchmark curve (`normalisation.score_from_share`,
  `load_benchmark().tablet(name)`), and averaged over the Tablets as the
  Score is. Deleting or adding clean code leaves it where it was; only
  flagged amounts move it. So it neither punishes deleting dead code nor
  rewards diluting.
- `Delta.held_score: Movement` — before is the before Score; after is the
  HeldScore. `None` (after) when it cannot be trusted: the Verdicts are not
  comparable, the before Verdict's Benchmark signature (`meta.benchmark.
  signature`) is not the shipped Benchmark's, or a Tablet measured after
  lacks `population` on either side. Per Tablet, `TabletMovement.held_score:
  float | None` with the same rule; `to_dict` gains `"held_score"` on both
  (additive).
- `render` prints `Score a -> b   held a -> c   strict …`.
- `regressed` is unchanged (Task 1's rule).
- Tests (each fails today):
  - deleting clean statements: Score falls, HeldScore equals the before
    Score;
  - fixing a flagged statement while deleting clean ones: Score may fall,
    HeldScore rises;
  - adding clean statements: Score rises (dilution), HeldScore unchanged;
  - a before Verdict from another Benchmark: `held_score.after` is `None`.
- The Loop prompt (`loop_template/prompt.md` steps 5–6) tells the agent to
  run `moses compare` and keep a change only when it exits 0 and the held
  Score rose, instead of "the Score went up".
- Found in the build, left for plan 5 (the Loop rebuild): the harness
  (`loop_template/check_invariants.py`) still refuses an iteration whose
  strict Score fell, so a fix that also deletes clean code can pass the
  prompt's held-Score rule and be refused by the harness.

### Task 5: `moses headroom` shows how far each unit is from a Budget cliff ✅
**Depends on:** none

**Files:** create `src/moses/headroom.py`; `src/moses/cli.py`;
`tests/unit/test_headroom.py`; `tests/integration/test_cli.py`

- **Headroom**: for a unit judged against a cliff Budget — one where crossing
  flips many Violations at once — how many steps of its own measure it is
  from the Budget, and how many Violations flip when it crosses. The cliff
  rules: #1 `shallow_module` (module depth; steps in statements), #2
  `high_coupling` (class CBO; steps in imported names), #8 `fan_out` and
  `god_module` (module fan-out, and fan-in + fan-out; steps in imports).
- Computed without changing a detector (signed sources stay as they are):
  run the Commandment's own `detect` with its effective RuleConfig (from the
  discovered `[tool.moses]`, as `judge` does) with the Budget relaxed so
  that every unit is reported (`depth_budget=inf`; `floor=-1`;
  `fanout_budget=-1`, `god_threshold=-1`, `god_min_fanout` kept). Each
  Violation's `detail` carries the measure (`depth`/`statements`/`surface`,
  `cbo`, `fan_out`/`fan_in`); the number of Violations a unit draws is what
  flips. The real Budget comes from the effective RuleConfig.
- Steps: #1, unflagged (depth ≥ Budget): statements − ⌈Budget·surface⌉ + 1
  statements fewer flips it; flagged: ⌈Budget·surface⌉ − statements more
  clears it (Budget as a `Fraction` of its decimal text, no float ceiling
  error). #2, #8: Budget − measure + 1 more flips; measure − Budget fewer
  clears it. `god_module` only for modules with fan-out ≥ `god_min_fanout`.
- `moses headroom PATH [--top N] [--all] [--config FILE]`: one line per
  unit, sorted by steps then by Violations at stake (descending), the `N`
  nearest (default 15) or all:
  `#1 shallow_module  pkg/settlement.py  depth 2.80, Budget 2.8  1 statement fewer flags 14`
  `#8 fan_out  pkg/app.py  fan-out 15, Budget 13  2 imports fewer clear 9`.
  A disabled Commandment is skipped. Exit 0. Library: `headroom(path,
  config=None) -> list[Edge]` (frozen dataclass: commandment, reason, file,
  symbol, measure, budget, steps, flagged: bool, at_stake).
- Tests: a module at exactly the depth Budget shows 1 statement and its
  surface-function count at stake; a flagged fan-out module shows the
  imports to remove; a `[tool.moses]` Budget override moves the edge; a
  disabled Commandment shows nothing; output sorted by steps; CLI prints
  lines and exits 0.

### Task 6: docs and the site say what is now true ✅
**Depends on:** Tasks 2–5

**Files:** `docs/spec.md` (Delta, CLI table and exit codes, `headroom`),
`docs/language.md` (**Move**, **HeldScore**, **Headroom**; Delta and
Fingerprint rows), `docs/lessons.md` (`[decision]`s: the worse-Tablet rule;
Moves pair by kind, the swap residual; HeldScore; Headroom by relaxed
Budget), `AGENTS.md` and `README.md` (agent usage: `compare` exit 0 and held
Score; `headroom`), `site/index.html` ("What it taught us", the compare.py
row, usage).

## Review
- [x] Code review requested (2026-12-14: no Critical or Important findings)
- [x] All feedback addressed: held Score not given when the two Verdicts
      measured different Tablets; headroom lists uncrossed cliffs first,
      counts fan-out in modules, says it counts suppressed Violations; the
      Loop prompt reverts on exit 2 or a missing held Score and treats a
      0.01 rise as rounding. Left: headroom lets a raising detector end in a
      traceback where `judge` would report an `error` row (minor).
- [x] Final verification passed: 1267 passed, validity gate exit 0,
      `uv lock --check` ok, no signed source changed.
