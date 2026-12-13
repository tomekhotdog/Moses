# The `compare` gate passes refactors that make nothing worse

**Goal:** `moses compare` (and `Delta.regressed`) stops failing changes that
made nothing worse, found when two good Loop iterations on Moses itself
(`1618d0f`, `ff381f3`) would both have been blocked.

**Evidence (2026-12-12 walkthrough):**

1. Iteration 1 deleted 27 clean statements. Duplication, ErrorHandling,
   ModuleDesign, Hygiene and Tests read as worse: their `flagged` was
   unchanged, but the population shrank, so the same flagged code became a
   larger share.
2. Iteration 2 merged two copies of an empty `except OSError: pass` in
   `loop_stop` into one `_signal_group` helper. The Fingerprint names the
   enclosing symbol, so the Delta reported two fixed and one new #18, and
   `compare` exited 1.

No signed source changes; no Benchmark rebuild.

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

### Task 2: a Violation that moved within its file is neither new nor fixed
**Depends on:** Task 1

**Files:** `src/moses/compare.py` (`compare`, `Delta`), `tests/unit/test_compare.py`, `tests/integration/test_cli.py`

- After Fingerprint matching, pair the unmatched: for each (Commandment,
  reason, file), take the unmatched `new` and the unmatched `fixed` in line
  order and pair them off, min(count new, count fixed) pairs. Each pair is a
  move: it leaves `new` and `fixed` and goes to a new field
  `moved: list[tuple[Violation, Violation]]` (before, after).
- `regressed` counts only the `new` that remain. `to_dict` gains
  `"moved": [{"before": …, "after": …}]` (additive). `render` prints
  `Moved: N` with `before -> after` locations, after Fixed.
- Suppressed Violations take no part in pairing (as today they are in no
  list but `suppressed`).
- Accepted residual: a Violation moved to another file is still fixed in
  one and new in the other.
- Tests:
  - iteration 2's case: two empty handlers in `loop_stop` become one in
    `_signal_group` → 1 moved, 1 fixed, 0 new, not regressed — fails today;
  - a renamed function's Violations read as moved, not fixed + new;
  - one #18 fixed in a file and a #18 added in another file → 1 fixed,
    1 new, regressed;
  - two new and one fixed of the same key → 1 moved, 1 new;
  - CLI: `compare` exits 0 on the move and prints `Moved: 1`.
- The module docstring's Fingerprint paragraph says what a move is.

### Task 3: pin the two gaming routes the Loop's agents declined
**Depends on:** none

**Files:** `tests/unit/test_adversarial_gaming.py`

Both agents saw a route and refused it; neither is pinned. Pin each as an
accepted residual (asserting today's behaviour, with a comment naming the
route and that a detector fix is plan 5 work, needing a Benchmark rebuild):

- #18: `with contextlib.suppress(Exception): risky()` swallows every error
  and draws no #18 Violation, where `try: risky() / except Exception: pass`
  does.
- #18 `returns_default`: an `except` that returns `float("-inf")` (a call)
  draws no Violation where one returning a literal default does.

Check first how the file pins residuals today and follow it.

## Review
- [ ] Code review requested
- [ ] All feedback addressed
- [ ] Final verification passed
