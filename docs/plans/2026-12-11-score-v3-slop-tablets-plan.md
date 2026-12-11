# Score v3, plan 2a — Duplication, ErrorHandling and Hygiene Tablets (DRAFT OUTLINE)

> **Status: outline only.** The decisions below are settled; the tasks still
> need their complete tests and code before `tomek-superpowers:build` can run
> them. Written at the end of a session that ran out of usage.

**Goal:** the three Tablets that catch agent-written slop gain `detect()`, and function mass stops depending on formatting.
**Architecture:** same strangler as plan 1 — `detect()` beside the untouched v2 `evaluate()`; v3-only rules never reach the v2 engine.
**Design:** `docs/plans/2026-12-11-score-v3-tablets-design.md`
**Inputs:** "Findings for the later plans" in `2026-12-11-score-v3-foundation-plan.md`.

Plan 2 is split in three: **2a** (this file), **2b** ModuleDesign and Clarity
(mean-based rules to per-unit Budgets, idiom exemptions, where #31 belongs),
**2c** Tests Tablet and the idiom checks.

---

## Decisions already made

- **Mass is `CC·√statements`**, not `CC·√SLOC`: the `def` plus every statement
  under it, docstrings aside. Re-wrapping and comments no longer move it (the
  Reformat invariance failure of plan 1). Record as a `[decision]`; update the
  **FunctionMass** and **FlaggedShare** rows in `docs/language.md`.
- **v3-only rules (#32, #33, #34) live in a `PREVIEW_COMMANDMENTS` list** in
  `commandments/__init__.py`, not in `ALL_COMMANDMENTS`, `DESCRIPTIONS` or
  `WEIGHTS`: the v2 engine iterates `DESCRIPTIONS`, so v2 output cannot change.
  `judge_tablets` merges both lists and runs #4, #32, #33, #34 even though the
  v2 enabled-set (`MVP_COMMANDMENTS`) never held them.
- **Spans.** A function-level smell spans the function; a pattern spans its
  own lines; every #7 finding spans one line.
- **Symbols.** Pattern rules name the innermost enclosing function or class,
  so Fingerprints survive line shifts. Two helpers go in `_ast_helpers.py`: an
  iterative `walk_with_symbol(tree)` and `symbol_at(tree)` for a line number.
- **Comments come from `tokenize`**, as a cached `SourceFile.comments`, so a
  `#` inside a string is never a comment (#17 today reads raw lines).

## Tasks

1. **Function mass counts statements.** `statements(function)` in
   `_complexity.py`; `function_masses` uses it; update the tests that pin
   masses; rebuild the seed Benchmark from the local cache; regenerate
   `evals/validity/report.md` and report what Reformat invariance now says.
2. **#18 detects swallowed failures** (first line-based Tablet: ErrorHandling
   appears in the preview). One Violation per handler, first match wins:
   `empty_handler`, `only_logs`, `returns_default`, `broad_no_reraise`
   (bare / `Exception` / `BaseException` with no `raise`). Span = the handler.
3. **#6 reworked.** `mixed_none_return` and `wide_raise_surface` (distinct
   raised types ≥ `raise_budget`, default 3); nested functions judged on their
   own; guard clauses no longer charged. Span = the function.
4. **#32 Defensive noise (new)** plus the `PREVIEW_COMMANDMENTS` registry:
   `try_heavy` (≥ 3 `try` in a function), `chained_get`
   (`.get(k, {}).get(…)`), `isinstance_ladder` (≥ 3 arms). Depends on 2.
5. **#3 and #4 detect** (`pass_through`, Span = function; `delegation_wrapper`,
   Span = class). Depends on 4 for #4's enablement.
6. **#17 detect** on real comment tokens (`SourceFile.comments`); Span = the
   run of commented-out lines.
7. **#16 rebuilt as clone detection** over normalised statement windows:
   variable names, argument names and literals abstracted; annotation names,
   attribute names kept; imports and docstrings break a window; the shortest
   window from each statement reaching `min_nodes` (default 30) is hashed;
   windows seen twice are flagged and overlapping ones merged per symbol.
   Must stay fast on django. Prototype before writing the task.
8. **#7 detect** with two fixes that apply to `detect` only:
   `import_side_effect` ignores method calls on module-level names
   (`app.include_router(…)`); `unused_import` honours `__all__`.
9. **#33 Dead code (new):** `unreachable` (statements after
   `return`/`raise`/`continue`/`break`), `unused_private` (module-level private
   function or class no file in the view names), `unused_parameter` (exempt:
   `self`/`cls`, `_`-prefixed, `*args`/`**kwargs`, decorated functions, stubs,
   dunders, methods of classes with bases).
10. **#34 Comments earn their place (new):** `todo_debris`,
    `unexplained_suppression` (`# noqa` / `# type: ignore` with no reason),
    `banner`, `restates_code` (every content word of the comment is an
    identifier word or keyword synonym of the next statement).
11. **ValiditySuite Injection check**, then rebuild the Benchmark and the
    report: injecting a clone, a swallowed failure, dead code or a narration
    comment into a Violation-free fixture raises its own Tablet's FlaggedShare
    and moves no other Tablet's score by more than 1 point. Depends on 2–10.

Tasks 2, 3, 6, 7, 8, 9, 10 are independent of each other; 1 is independent of
all; never run two implementers at once.

## Review
- [ ] Code review requested
- [ ] All feedback addressed
- [ ] Final verification passed
