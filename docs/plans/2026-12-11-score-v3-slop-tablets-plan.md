# Score v3, plan 2a — Duplication, ErrorHandling and Hygiene Tablets

**Goal:** the three Tablets that catch agent-written slop gain `detect()`, and no share depends on formatting.
**Architecture:** the same strangler as plan 1 — `detect()` beside the untouched v2 `evaluate()`; rules minted for v3 never reach the v2 engine. Size is counted in statements everywhere.
**Design:** `docs/plans/2026-12-11-score-v3-tablets-design.md`
**Inputs:** "Findings for the later plans" in `2026-12-11-score-v3-foundation-plan.md`.

Plan 2 is split in three: **2a** (this file), **2b** ModuleDesign and Clarity
(mean-based rules to per-unit Budgets, idiom exemptions, where #31 belongs),
**2c** the Tests Tablet and the Idioms check.

## How this plan was built

Not by the usual implementer-per-task route. Several of the design's rules
could not be written down as planned without first measuring them, so the work
was prototyped in a scratch clone against the corpus and the five pinned
Benchmark checkouts, test-first, and each rule was sampled for precision
before it was kept. The measurements changed the design in six places (see
`docs/lessons.md`, entries dated 2026-12-11). The result was then moved to
`main` and reviewed by independent reviewers.

---

## Tasks

### Task 1: Function mass counts statements ✅
`_complexity.statements(function)`: the `def` and every statement under it,
docstrings aside. `function_masses` uses `CC·√statements`.
Why: mass by lines moved up to 0.035 when a file was re-printed.
Tests: `tests/unit/test_complexity_primitives.py`, `tests/unit/test_validity.py`.

### Task 2: Every other Tablet counts statements too ✅
`tablets.statement_share` replaces `line_share`; `_ast_helpers.statement_lines`
gives each statement its own lines (a compound statement: its header).
A Span flags every statement it touches; a Span wholly in comments is charged
one statement per comment line. `SourceFile.comments` reads comments from the
token stream.
Why: a line-based share moved 0.093 when comments were removed.
Tests: `tests/unit/test_flagged_share.py`, `tests/unit/test_c17_detect.py`.

### Task 3: #18 detects swallowed failures ✅
One Violation per handler, first match wins: `empty_handler`, `only_logs`,
`returns_default`, `broad_no_reraise`. Span: the handler.
Shared helpers `walk_with_symbol`, `own_nodes`, `symbol_at` in `_ast_helpers`.
Tests: `tests/unit/test_c18_detect.py`.

### Task 4: #6 reworked ✅
`mixed_none_return` (only when the annotation does not declare `None`) and
`wide_raise_surface` (distinct raised types ≥ `raise_budget`, default 3).
Nested functions are judged on their own. Span: the function.
Tests: `tests/unit/test_c06_detect.py`.

### Task 5: #32 Defensive noise, and the preview registry ✅
`try_heavy` (≥ 3 `try` of its own), `chained_get`, `isinstance_ladder`
(≥ 3 arms). `PREVIEW_COMMANDMENTS`, `Config.preview`, `Config.detects()`;
`Commandment.evaluate` is no longer abstract.
Tests: `tests/unit/test_c32_detect.py`.

### Task 6: #3 and #4 detect ✅
`pass_through` (Span: the function) and `delegation_wrapper` (Span: the class).
Tests: `tests/unit/test_c03_c04_detect.py`.

### Task 7: #17 detects on comment tokens ✅
Blocks of own-line comments; the widest sub-block that parses and in which
some statement does something. Span: those lines.
Tests: `tests/unit/test_c17_detect.py`.

### Task 8: #16 rebuilt as Clone detection ✅
`commandments/_clones.py`, `find_clones(codebase, min_nodes)`; RuleConfig
`min_clone_nodes = 30`. One Violation per copy, with `also_at`.
Tests: `tests/unit/test_c16_detect.py`.

### Task 9: #7 detects ✅
One line per finding. Wiring an object the module made is not import-time
work; an import listed in `__all__` or imported under its own name is used;
missing docstrings are not flagged.
Tests: `tests/unit/test_c07_detect.py`.

### Task 10: #33 Dead code ✅
`unreachable`, `unused_private`, `unused_parameter` (only where the function
owns its signature).
Tests: `tests/unit/test_c33_detect.py`.

### Task 11: #34 Comments earn their place ✅
`restates_code`, `banner`, `todo_debris`, `unexplained_suppression`.
Tests: `tests/unit/test_c34_detect.py`.

### Task 12: ValiditySuite Injection check; Benchmark and report rebuilt ✅
`evals/validity/checks.injection` with fixtures under
`evals/validity/fixtures/injection/`. The reformat check disables #17 and #34.
Tests: `tests/unit/test_validity.py`.

### Task 13: Review fixes ✅
Four independent reviewers read the result (ErrorHandling; Duplication;
Hygiene; shares and the ValiditySuite), each sampling the five Benchmark
checkouts. Their findings were fixed test-first in four commits
("ErrorHandling review", "Duplication review", "Hygiene review", "share
review"); what was not fixed is listed under Findings.

## Review
- [x] Code review requested
- [x] All feedback addressed
- [x] Final verification passed

Verified on 2026-12-11: `pytest tests -rs` gives 651 passed, 1 skipped
(Immutability not measured on a fixture). The v2 Verdict (everything but the
`"v3"` key and the timestamp) is byte-identical before and after this plan on
six trees: the two fixture directories, Moses' own source, two corpus
solutions and the flask checkout. The Benchmark was rebuilt from the pinned
checkouts. `python -m evals.validity`: Helper-split, Reformat invariance
(0.000 over 105 files, four transforms) and Injection (4 of 4) pass; Beats
size orders 24 of 24 pairs (size alone 21; three discordant pairs, p = 0.25,
too few to gate); Spread is reported only (five repositories).

Per Tablet on the 24 corpus pairs (clean better / tie / primitive better):
Complexity 23 / 0 / 1, Duplication 7 / 17 / 0, ErrorHandling 0 / 24 / 0,
Hygiene 16 / 4 / 4.

## Findings for plans 2b, 2c and 3

- **ErrorHandling has no evidence yet.** It ties on all 24 corpus pairs:
  single-file puzzle solutions have no error handling to judge. Its validity
  rests on the Injection check and on sampling. The Benchmark of plan 3 and
  the pilot repositories are where it will be tested.
- **Every new Tablet is narrow across the five seed repositories** (shares of
  0.5% to 7%). That is what a share of flagged statements looks like for
  pattern rules; Normalisation against the Benchmark is what turns it into a
  score, and five repositories are not a scale.
- **Function-wide Spans dominate two rules.** #6 and #32 flag the whole
  function, so one 230-statement function with three `try` blocks outweighs
  fifty swallowed failures. Plan 3 should decide, with the Benchmark in hand,
  whether these should span the offending statements instead.
- **#6 `mixed_none_return` fires often on unannotated code** (django 188) and
  not at all on annotated code. It measures "undeclared Optional"; whether
  that deserves its weight in ErrorHandling is a question for plan 3.
- **Still counted in lines:** #1 and #26 (`FunctionInfo.non_blank_loc`,
  `sloc`), and the overview's `non_blank_loc`. Plan 2b moves #1, plan 2c #26.
- **Run time.** `run()` on Moses' own source: 3.88 s before this plan, 5.89 s
  after (+52%); each detector parses comments and walks every tree again. The
  CodeIndex of plan 4 is where this is paid back.
- **Deep expressions.** `iter_functions` and `parse_file` no longer die on a
  deeply nested expression, but the `ast.NodeVisitor`s of #12 and #14 still
  recurse; such a file turns those rows into `error` for the whole Codebase.
- **Preview enablement is a stopgap.** `Config(enabled={…})` does not narrow
  `Config.preview`; only `from_file` and `with_overrides` do. Plan 3 removes
  the split.
- **Symbols.** #4 names a class by its bare name (a nested `Meta` collides
  with a top-level one); a Clone merged from several runs takes the symbol of
  its first run. Both only affect Fingerprint ordinals.
- **The Injection base is small and clean**, so the check shows that a Tablet
  sees its smell and that no other Tablet claims it, not that dilution stays
  under a point on a large file with Violations of its own.
- **Moses judging its own repository root** would judge
  `evals/validity/fixtures/`, which hold smells on purpose.
- **Not flagged, by decision or limit:** `contextlib.suppress`; a narrow
  handler that only `continue`s; a function that falls off its end beside a
  `return value`; module-level clones; private names reached by a computed
  `getattr`; `# pragma`, `# pyright`, `# nosec`; `XXX` used as a placeholder
  is flagged as debris.
