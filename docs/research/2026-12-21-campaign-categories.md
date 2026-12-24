# What a Moses campaign fixed, and which of it a lint rule can stop

*Anonymised summary of a private study, 2026-12-21. The repository is an
AI-generated Python service of about 25,000 lines of non-test code. Its name,
organisation, paths and people are left out.*

## The campaign

Over three days, 107 pull requests made under the `moses compare` gate raised
the repository's **Score** by 18.27 points. Each pull request was read, given
one category a level above the Commandments, and one guard class: what, if
anything, could have kept the problem out mechanically.

| Guard class | Meaning |
|---|---|
| P | A precise stock rule (ruff, pyright, pylint, vulture, coverage) flags the old code. |
| B | A stock threshold rule flags it (length, parameters, nesting, fan-out). The threshold is a choice. |
| X | No stock rule, but a small custom AST check with an exact signature does. |
| H | A deterministic detector exists, but it is heuristic: its findings need a reader. |
| J | Nothing mechanical separates the old code from acceptable code: a reviewer is needed. |

## The nine categories

| Category | PRs | Score gain | P | B | X | H | J |
|---|---|---|---|---|---|---|---|
| Accretion: code grew by appending | 27 | +3.45 | | 20 | | 4 | 3 |
| Leftovers: nothing was ever removed | 20 | +2.04 | 19 | | 1 | | |
| Forked copies: copy, then edit | 19 | +4.99 | 1 | | 1 | 7 | 10 |
| Unproven behaviour | 11 | +2.83 | 4 | | 1 | | 6 |
| Checker silenced | 10 | +1.22 | 10 | | | | |
| Wiring bent out of shape | 6 | +0.86 | 3 | | | | 3 |
| Latent defect | 5 | -0.07 | 1 | | | | 4 |
| Work at import | 4 | +0.75 | 1 | | 3 | | |
| Narration and defensive noise | 4 | +2.20 | | 1 | 1 | | 2 |
| Other | 1 | +0.00 | | | | | 1 |
| **Total** | **107** | **+18.27** | **38** | **21** | **8** | **12** | **28** |

- **Accretion** is #11, #12, #13, #14, #23 and #24, with most of #5 and #27.
  Each feature added one more parameter, branch or block to an existing
  function, and nothing was regrouped afterwards. Examples: a 110-statement
  `main`, and response builders taking 17 and 19 parameters. Values were often
  passed next to the object they came from, which is where one latent defect
  lived: one caller passed a literal `True` where every other caller passed
  the setting.
- **Leftovers** is #33, #7 `unused_import`, and the #1 and #8 flags that went
  when a member or an import went. Features had been scaffolded with tests and
  never wired in: a metrics module of 240 source lines with 589 test lines, an
  alert path, a runtime module. The tests made them look alive. The old
  implementation sat beside its replacement, parameters went unread, and
  re-exports were kept "for test patching" after their last user had gone.
  This is the category stock linters handle best.
- **Forked copies** is #16, plus the #23, #24 and #18 flags inside the copies.
  Scripts re-implemented service functions, and the copies drifted: one
  script's full mode skipped three steps the service ran. This is the weakest
  category for any rule, because no rule says "call the service function".
- **Unproven behaviour** is #26: tests that could not fail, and scripts with no
  tests. Six of the 11 pull requests added direct tests for modules already
  reached through a route or a facade. Coverage would not have flagged them;
  they answered #26's import-based rule. That is busywork Moses created.
- **Checker silenced**: 18 `# type: ignore[...]` comments with mypy codes,
  which under pyright each hid every error on its line. Also missing
  annotations, allowed by per-file ignores.
- **Wiring bent out of shape**: production code imported a module inside
  function bodies so that tests could patch it, which made an eight-module
  import cycle. Also rules living in the wrong module.
- **Work at import**: scripts parsed `sys.argv`, set the environment,
  configured logging and ran loops at module scope.

## What it changed in Moses

Done in `docs/plans/2026-12-24-campaign-findings-plan.md`:

- **#26** counts a module as tested when its sole importer is tested, and
  follows re-export chains to the end. This answers the six busywork pull
  requests. On the Benchmark, 77 of 80 repositories' Tests shares fell, and
  none rose.
- **#33** with `[tool.moses.rules.C33] application = true` flags public names
  and modules that no source code uses, even when tests use them. It is off by
  default, because a library's API has no callers inside the library.
- **`compare`** lets a dead wrapper be deleted together with its test. The one
  case that failed was a #30 TinyClass the wrapper had hidden, and #30 no
  longer counts a forwarding method.
- **A guide** to the stock rules that keep a campaign's gains:
  [lock-in](../guides/lock-in.md).

## Rules the campaign left at zero

Counts are findings before and after the campaign. A rule at zero after the
campaign can be switched on at no cost.

| Rule | Before | After |
|---|---|---|
| pyright `reportUnusedImport = "error"` | 27 | 0 |
| pyright `enableTypeIgnoreComments = false` | 18 | 0 |
| ruff `E402` on `scripts/` | 30 | 0 |
| ruff `PLR0915`, `max-statements = 50` | 7 | 0 |
| ruff `PLR0912`, `max-branches = 12` | 6 | 0 |
| ruff `C901`, `max-complexity = 15` | 6 | 0 |
| pylint `cyclic-import` | 7 | 0 |
| `# noqa: F401` outside `__init__.py` | 17 | 0 |
| module-level work (custom AST check) | 11 | 0 |
| ruff `ARG001` | 30 | 4 |
| tests with no assertion (custom) | 11 | 3 |
| package modules nothing imports (custom) | 7 | 2, both legitimate |
| ruff `PLR0915`, `max-statements = 30` (Moses's Budget) | 23 | 9 |
| ruff `BLE001` | 30 | 15 |
