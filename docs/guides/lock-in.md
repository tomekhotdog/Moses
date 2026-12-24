# Lock in a campaign

A Moses campaign (an agent working through `moses judge`, `moses prompt` and
`moses compare`, by hand or in the Loop) moves a repository's **Score** by
removing **Violations**. Without a gate, those problems come back with the next
feature. Moses can be that gate (`moses compare` in CI), but it is not the only
one: about half of what a campaign removes is also caught by a stock rule of
ruff, pyright, pylint or vulture. Most of those rules are cheap to run on every
commit, and many of them will have **no findings at all** once the campaign is
done. Switch those on before the gains wear off.

This guide is drawn from a study of one campaign of 107 pull requests on an
AI-generated service repository ([summary](../research/2026-12-21-campaign-categories.md)).
In that repository, 59 of the 107 problems were caught by a stock rule, but
the rules were already there and turned off.

## Five habits

1. **Gate every directory Moses judges.** Its CI ran `ruff check src/` and
   `pyright src/`, but Moses also judged `scripts/`. `scripts/` was a tenth of
   the code and accounted for 32 of the 107 pull requests, more than a quarter
   of the Score gain, and three of the five latent defects. One of those
   defects, an attribute that did not exist, was a pyright error nobody saw
   because pyright never ran there.
2. **A warning nobody reads is a rule switched off.** pyright printed 1,598
   warnings before the campaign. `reportUnusedImport` was one of them, and
   matched Moses's 27 `unused_import` Violations exactly. Make the rules you
   keep errors, and drop the rest.
3. **Make suppressions name what they hide.** `# type: ignore[arg-type]`
   carries a mypy code, and pyright does not read mypy codes, so under pyright
   each one hid every error on its line. Set `enableTypeIgnoreComments = false`
   and use `# pyright: ignore[rule]`. In ruff, `PGH004` stops a bare `# noqa`,
   and `RUF100` removes one that no longer suppresses anything.
4. **Per-file ignores and loose thresholds are where problems settle.**
   `max-complexity = 40` could never fire. A per-file ignore of `ANN` for
   three packages left only one package with type annotations checked.
5. **Switch on what is already at zero, ratchet the rest.** After a campaign,
   run each candidate rule and count its findings. A rule at zero goes on
   today, at no cost. A rule with a short remainder goes on after that
   remainder is fixed, or listed as accepted. A rule with many findings goes
   on only for new and changed code (a baseline, or ruff's `--diff`), or with
   a count that may only fall.

## Moses reasons and their nearest stock rules

"Precise" means the stock rule flags the same thing with few false positives.
"Threshold" means you choose the number; where Moses has a **Budget** from its
80-repository **Benchmark**, it is given here as the starting point. Rule codes
are ruff unless named otherwise. Check the counting in your tool's version:
ruff's thresholds flag *above* the value you set, and its ways of counting
statements, nesting and arguments are not the same as Moses's.

| Moses | What it flags | Stock rule | Kind |
|---|---|---|---|
| #7 `unused_import` | an import nothing uses | `F401`; pyright `reportUnusedImport = "error"` | precise |
| #7 `import_side_effect` | work done at import time | `E402` catches part of it (code before imports); no stock rule for the rest | partial |
| #7 `resource_unsafe` | `open()` outside a `with` | `SIM115` | precise |
| #7 `dangerous_construct` | `eval`/`exec`, `shell=True`, mutable defaults | `S307`, `S102`, `S602`, `B006` | precise |
| #33 `unused_parameter` | a parameter the body never reads | `ARG001` (functions), `ARG002` (methods) | precise |
| #33 `unused_private`, `unused_public`, `orphan_module` | code nothing uses (the last two only with `[tool.moses.rules.C33] application = true`) | pyright `reportUnusedFunction`/`reportUnusedClass` (private names); vulture over source **with tests excluded**, using `--ignore-decorators` for routes and validators | precise / heuristic |
| #33 `unreachable` | statements after `return`/`raise` | `PLW0101` (preview) | precise |
| #34 `unexplained_suppression` | a bare `# noqa` or `# type: ignore` | `PGH004`, `PGH003`; pyright `enableTypeIgnoreComments = false` | precise |
| #17 | commented-out code | `ERA001` | precise |
| #18 | an empty or swallowing `except` | `S110`, `E722`, `BLE001` | precise (`BLE001` needs review: some handlers isolate failures on purpose) |
| #25 | magic numbers | `PLR2004` | precise |
| #11 | a function over its statement Budget (30) | `PLR0915`, `max-statements = 30` | threshold |
| #12 | cognitive or cyclomatic complexity at or over 30 | `C901`, `max-complexity`; start at 15 if the campaign left nothing above it | threshold |
| #13 | four or more parameters | `PLR0913`, `max-args`; Moses's Budget is 3 allowed | threshold |
| #14 | nesting four deep | `PLR1702`, `max-nested-blocks = 3` | threshold |
| #31 | a class too big to hold in mind | `PLR0904` (public methods), `PLR0902` (instance attributes) | threshold |
| #8 cycles | an import cycle | pylint `cyclic-import` (`R0401`); `PLC0415` (import inside a function) catches the usual workaround | precise |
| #8 fan-out | a module importing over 13 first-party modules | no stock rule | — |
| #16 | Clones | pylint `duplicate-code` (`R0801`) is a weak stand-in: it compares across files only | heuristic |
| #26 `no_assertions` | a test that cannot fail | no stock rule; a short AST check, or mutation testing | — |
| #26 `untested_module` | a module no test reaches | coverage with a per-file floor; `fail_under` alone is a global floor | threshold |
| #1, #2, #3, #5, #15, #22, #23, #24, #27–#30, #32 | design-level smells | no stock rule; keep `moses compare` as the gate | — |

## What no rule catches

About a quarter of the campaign's pull requests needed a reader: a script that
re-implemented a service function and then drifted from it, a rule that lived
in the wrong module, or a test added for a module already covered. Keep
`moses compare` in CI for the reasons with no stock rule, and keep review for
what neither can see.
