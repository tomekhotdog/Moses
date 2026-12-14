# Moses — Specification

Moses is a **code quality oracle for Python**. It reads a source tree, finds
located **Violations** of 34 **Commandments** distilled from Ousterhout
(*A Philosophy of Software Design*), Martin (*Clean Code*), McConnell
(*Code Complete*), the GoF, the testing canon and the SlopCodeBench slop
catalogue, groups them into seven **Tablets**, and emits a **Verdict**: a
Score in [0, 100], a Grade A–F, a score per Tablet, ranked Hotspots,
machine-readable JSON, and an HTML report.

The scorer is **pure Python (the standard library's `ast`)** — no LLM, no
network, fully deterministic. An LLM appears only in the optional autonomous
**Loop**, where it plays the developer; Moses remains the judge.

**Build status (2026-12-12).** Plans 1–4 are shipped: everything this spec
describes except Commandment #19 (planned) and the pilot guide (plan 5). The
Loop is experimental: it starts its agent with file edits only, so it cannot
run the checks its brief asks for (plan 5 replaces it).

## The primitive

```python
import moses

verdict = moses.judge("path/to/repo")        # config discovered from the repo
delta = moses.compare(before, verdict)       # what changed between two Verdicts
```

`judge` and `compare` are the supported library surface (`moses.__all__`:
`judge`, `compare`, `Config`, `Verdict`, `Delta`). Every other use — a CI
ratchet, an agent hook, the Loop — is built on these two calls. `compare`
takes Verdicts, saved Verdict dicts or JSON paths; `Verdict.from_dict`
refuses another `schema_version`.

A **Delta** holds `new`, `fixed`, `moved` and `persisting` Violations
(counted Violations only), `suppressed` (newly suppressed — suppressing a
Violation is never reported as fixing it), the Score, the **HeldScore**, the
strict Score and per-Tablet movement (score, held score, share, population),
and `comparable` with `reasons`: Moses version, Benchmark signature, enabled
Commandments, configuration hash, or judged scope differ.

A Fingerprint is the Commandment, reason, file, enclosing symbol and the
Violation's ordinal among Violations with the same key, so inserting code
above leaves it unchanged. A rename, a split or a move to another file
changes it; so after Fingerprint matching, each Violation left fixed pairs
with one left new of the same Commandment and reason — first in its own
file, in line order, then across files — and the pair is a **Move**. `new`
and `fixed` are the net change per kind. Accepted cost (pinned in
`tests/unit/test_adversarial_gaming.py`): fixing one Violation and adding
another of its kind elsewhere reads as a Move.

The **HeldScore** is the Score the "after" Verdict gets when each Tablet's
flagged amount is divided by the "before" Verdict's population, on the same
Benchmark curve: deleting or adding clean code leaves it where it was, so it
neither punishes deleting dead code nor rewards dilution. It is not given
when the Verdicts are not comparable, the "before" Verdict was scored on
another Benchmark, the two did not measure the same Tablets, or a Tablet
does not say what it flags (or its population is empty or in another unit).

## Pipeline

```
discover(path)        project root, source roots, test paths, config
      │
load_codebase         tracked, unignored, non-generated .py files
      │               each with a CodeIndex built once
      ▼
Commandments          each returns Violations (or not_measured)
      │               per-rule try/except → status "error"
      ▼
Tablets               FlaggedShare = union of Spans / population
      │
Normalisation         FlaggedShare → score, against the Benchmark
      ▼
Verdict               Score, Grade, Tablets, Commandments, Violations,
                      Hotspots, skipped files, meta
```

## Scoring

### Violations and Spans

A Commandment detects **Violations**. Each names a **Span**: the evidence of
the smell, not its container. A pattern spans its statement; an over-budget
function spans the function; a smell of a signature spans the `def`
statement; deep inheritance spans the `class` statement; an over-coupled
class spans the statements that use imported names; a shallow module spans
its public signatures; a dependency smell spans the import statements. Only a
whole small unit (an incohesive class, a class that is a function in
disguise) is spanned whole. A Span that names a column names one statement,
so two statements sharing a line can be told apart. Each Violation carries a
**Fingerprint** that survives line shifts.

Spanning containers made a share follow the size of the container: with
whole-class and whole-module Spans, a few very large classes decided the
ModuleDesign share of every seed repository.

### FlaggedShare

A Tablet's metric is the share of its population flagged by the union of its
Commandments' unsuppressed Spans:

```
FlaggedShare = |flagged statements| / |statements of the population|
```

A statement hit by three Commandments is charged once. A Span flags every
statement it touches; a compound statement counts by its header, and the
statements in its body count themselves. Docstrings are not counted. A Span
that lies wholly in comments (commented-out code, a banner) is charged one
statement per comment line; a comment that is not flagged weighs nothing.

Size is counted in statements, never in lines, so that re-wrapping code,
spacing it out, or adding comments and docstrings cannot move a share.

The Complexity Tablet weights functions by mass, `CC · √statements`, over
all functions: the measure SlopCodeBench calls erosion, with statements in
place of lines.

Source Tablets see non-test files only. The Tests Tablet sees the test files
too, and flags source modules that no asserting test imports (directly, or
through one re-export by a package's `__init__`) and tests that assert
nothing. Every Tablet's population is the source code, the Tests Tablet's
included: its share is the part of the source no test speaks for, so writing
more tests of what is already tested cannot make an untested module weigh
less. A test that asserts nothing is reported and weighs nothing itself, but
a test file whose tests all assert nothing speaks for nothing it imports.

### Normalisation

A Tablet score is the position of its FlaggedShare among the **Benchmark**
repositories: 100 at share 0, 95 at the best Benchmark repository, 5 at the
worst, 0 at share 1, piecewise linear between quantiles. **A Tablet score of
50 means "the median Benchmark repository".** Each Commandment gets a score
the same way from its own FlaggedShare.

### Score

```
Score = mean of measured Tablet scores
```

No Weights, no sharpening exponent. `strict_score` is the same computation
with suppressed Violations counted.

| Grade | Score |
|-------|-------|
| A | ≥ 80 |
| B | ≥ 65 |
| C | ≥ 50 |
| D | ≥ 35 |
| E | ≥ 20 |
| F | < 20 |

### Tablets

| Tablet | Commandments |
|---|---|
| Complexity | #11 small functions, #12 cognitive complexity, #13 few parameters, #14 shallow nesting, #31 class complexity |
| Duplication | #16 clones, #3 pass-through methods, #4 layers add abstraction, #17 commented-out code |
| ErrorHandling | #18 swallowed failures, #6 define errors out of existence, #32 defensive noise |
| ModuleDesign | #1 deep modules, #2 loose coupling, #8 dependency architecture, #21 cohesion, #22 Law of Demeter, #28 program to interfaces, #29 composition, #30 pattern parsimony |
| Clarity | #5 pull complexity downward, #9 names, #10 one name per concept, #15 command-query separation, #23 narrow scope, #24 immutability, #25 magic numbers, #27 data over primitives |
| Hygiene | #7 code hygiene, #33 dead code, #34 comments earn their place |
| Tests | #26 test health, #19 test isolation (planned), #20 mutation kill rate (`--deep`) |

### Anti-gaming properties

- **Helper folding.** #12 folds a private helper into the function on whose
  behalf alone it is used (however often, however indirectly) before applying
  its Budget, and flags the helper along with the function; splitting a
  function into private helpers to dodge the Budget gains nothing. Public
  helpers and helpers moved to another module are not folded.
- **No test dilution.** Test code is scored only in the Tests Tablet, and no
  Tablet's population counts it.
- **No layout dilution.** Shares count statements: blank lines, wrapping,
  comments and docstrings add nothing to a population.
- **Counted suppression.** `# moses: ignore[C30]` (several: `C30, C2`)
  trailing the first line of a Violation's Span, or alone on the line above
  it (above the first decorator for a decorated `def` or `class`), removes
  that Violation from `score` but not from the Verdict or `strict_score`. A
  bare `# moses: ignore` or an unknown number is an error and suppresses
  nothing; a suppression that matches nothing a measured Commandment found
  is reported as stale. The Loop judges by `strict_score`, and the Benchmark
  records strict shares.
- **Comparability.** `compare` reports when two Verdicts differ in Moses
  version, Benchmark, enabled Commandments or scope, and reports absolute
  flagged amounts and the HeldScore alongside shares.

### Status values

- `measured` — the Commandment ran. Zero Violations is still `measured`.
- `not_measured` — nothing to look at (no classes, no tests), or #20
  without `--deep`. A Tablet is `not_measured` only when all its
  Commandments are, and is then excluded from the Score. A disabled
  Commandment has no row at all, and a Tablet with no enabled Commandment is
  left out of the Score.
- `error` — the Commandment raised; it contributes no Violations and the run
  continues. A Tablet is `error` when none of its Commandments could be
  measured and at least one raised; it is then excluded from the Score like a
  `not_measured` one, and reported.

When nothing is measured the Score and Grade are `null` and `judge` exits 2;
the Loop rejects such an Iteration.

## The Benchmark

60–100 open-source Python repositories pinned by commit in
`evals/benchmark/repos.toml`, weighted towards services. Scoring them
produces `evals/benchmark/metrics.json` and the shipped quantile table
`src/moses/data/benchmark.json`.

**Budgets** — the per-unit thresholds in each `RuleConfig` — are proposed
from the pooled Benchmark distribution and then fixed as defaults.

`benchmark.json` records a signature of the detector sources and
`RuleConfig` defaults; a test fails when it is stale.

## The Verdict shape

Fields marked *plan 4* are designed but not yet emitted.

```jsonc
{
  "schema_version": 2,
  "score": 58.4,
  "strict_score": 57.9,                        // suppressed Violations counted
  "grade": "C",
  "tablets": [
    { "name": "Complexity", "status": "measured", "flagged_share": 0.31,
      "score": 54.0, "strict_score": 53.1,
      "population": { "unit": "mass", "size": 9120.4, "flagged": 2827.3 },
      "commandments": [
        { "number": 12, "name": "Low cognitive complexity",
          "status": "measured", "flagged_share": 0.27, "score": 49.0,
          "violation_count": 14, "suppressed_count": 1 } ] }
                                           // "error": "…" only when it raised
  ],
  "commandments": [                            // flat copy of the Tablet rows
    { "tablet": "Complexity", "number": 12, "name": "Low cognitive complexity",
      "status": "measured", "flagged_share": 0.27, "score": 49.0,
      "violation_count": 14, "suppressed_count": 1 }
  ],
  "violations": [                              // all of them, never truncated
    { "commandment": 12, "reason": "over_budget", "file": "app/views.py",
      "line": 88, "end_line": 161, "symbol": "OrderView.post",
      "detail": { "cognitive": 41, "cyclomatic": 18, "folded_helpers": 2 },
      "fingerprint": "9f2c…",
      "suppressed": false }
  ],
  "hotspots": [                                // ranked by contribution
    { "file": "app/views.py", "contribution": 0.012,
      "tablets": { "Complexity": 0.031, "ErrorHandling": 0.004 },
      "commandment_hits": { "12": 3, "18": 2 } }
  ],
  "suppressions": { "count": 3,
                    "errors": [ { "file": "app/db.py", "line": 15,
                                  "text": "# moses: ignore",
                                  "reason": "names no Commandment: …" } ],
                    "stale": [ { "file": "app/api.py", "line": 12,
                                 "commandments": [9] } ] },
  "skipped_files": [ { "file": "api/v1/models_pb2.py", "reason": "generated" },
                     { "file": "legacy/latin1.py", "reason": "not UTF-8" } ],
  "overview": { "file_count": 212, "loc": 38210, "non_blank_loc": 31840,
                "language_mix": { "python": 212 }, "test_file_count": 96,
                "excluded_file_count": 41 },
  "meta": { "tool_version": "0.1.0", "timestamp": "…", "commit": "…",
            "platform": "…", "deep": false,
            "benchmark": { "repositories": 80, "signature": "c895…" },
            "config": { "file": "pyproject.toml", "sha256": "ecf3…" },
            "discovery": { "method": "git" }, "scope": "src/app" }
}
```

A Hotspot's `contribution` is the mean over measured Tablets of the share of
each Tablet's population that the file's flagged Spans cover; its parts sum to
the Tablet shares.

## Configuration

One format, TOML: a `[tool.moses]` table in `pyproject.toml`, or a
`moses.toml` whose top level is the table. It is discovered upward from the
judged path (a `pyproject.toml` without the table is passed over), stopping
at the git root or the filesystem root; both a configured `pyproject.toml`
and a `moses.toml` in one directory is an error. `--config FILE` overrides
discovery. The **project root** is the directory holding the config, else
the git root, else the judged path; every path in the Verdict is relative to
it.

```toml
[tool.moses]
source = ["src"]                  # default: everything discovered
tests = ["tests"]                 # default: the test-file guess
exclude = ["scripts/legacy"]
disable = [28]

[tool.moses.rules.C12]
violation_threshold = 25          # any RuleConfig field, type-checked
```

Globs follow gitignore: `*` and `?` stay within a path segment, `**` spans
any number of segments; a glob without `/` matches a name at any depth, one
with `/` matches from the project root; a glob matching a directory matches
everything below it. Absolute globs and `..` are refused.

**Tests.** With `tests` declared, a file is a test only if it matches, and
judging a sub-path (`moses judge src/pkg`) brings in the project's matching
test files as tests. Without it, a file is a test by name: `test_*.py`,
`*_test.py`, `conftest.py`, or anything under a `tests` or `test` directory.
When no test file is found the reports say so beside the Tests Tablet.

Unknown keys, unknown rules, unknown fields and wrong types are errors that
name the key and the file (`judge` exits 2).

**Discovery.** Inside a git work tree the candidates are the files `git
ls-files --cached --others --exclude-standard` lists (tracked, and untracked
but not ignored); `.gitignore` decides what is build output or a
virtualenv. Outside git, a walk that skips the usual names (`build`,
`.venv`, caches, …). Always left out and counted in
`overview.excluded_file_count`: numbered migrations
(`**/migrations/[0-9]*.py`), vendored trees (`vendor`, `_vendor`,
`third_party`, `site-packages`), files outside `source`, and `exclude`.
Left out and listed in `skipped_files` with the reason: generated files
(`*_pb2.py`, `*_pb2_grpc.py`, "DO NOT EDIT" or "@generated" in the first five
lines, "generated by" on a comment line there), files that are not UTF-8,
unreadable files, and syntax errors. A module left out is still a module:
imports of it resolve to it, not to its package. `meta.discovery` says how
files were found (`git`, `walk`, `file`, and the git error when it fell
back).

## CLI surface

```
moses judge <path> [--config f] [--enable N] [--disable N] [--exclude glob]
                   [--json out.json] [--html out.html] [--deep] [--quiet]
                   [--fail-under N [--strict]]
moses compare <before.json> <after.json> [--json out.json] [--force]
moses headroom <path> [--top N] [--all] [--config f]   # distance of each module and class from a Budget cliff
moses prompt <N> [<path>]              # refactoring brief for Commandment N (+ its Violations)
moses loop init|run|watch|stop|check|status …
moses --version
```

| Command | 0 | 1 | 2 |
|---|---|---|---|
| `judge` | judged, whatever the Grade | the Score (`--strict`: the strict Score), rounded to two decimals, is under `--fail-under` | usage or configuration error; `--strict` without `--fail-under`; nothing measured |
| `compare` | no new Violation, no Tablet worse | a Violation is new (one more of its kind than before; a Move is not new), or a Tablet is worse: its score fell and it flags more, both at two decimals (the score alone when a Verdict does not say what the Tablet flags) | unreadable or invalid Verdict, another `schema_version`, or not comparable without `--force` (the reasons are printed) |

A Tablet measured on only one side never counts as worse. With `--force`
the Delta begins `NOT COMPARABLE`; across a disabled rule its Violations
then read as fixed, which is what the refusal exists to stop.

`headroom` lists **Headroom** for the cliff Budgets, where crossing flips
many Violations at once: #1 `shallow_module` (module depth, in statements),
#2 `high_coupling` (class CBO, in imported names), #8 `fan_out` and
`god_module` (in imported modules). Each line is a unit, the steps of its
own measure to the Budget, and the Violations that flip when it crosses
(suppressed ones included, as in the strict Score); units not yet flagged
come first, each part nearest first. It runs each detector with its Budget relaxed, so it
changes no detector; it exits 0, or 2 on a configuration error.

## Evidence: the ValiditySuite

Moses' claim to measure quality rests on `evals/validity/`, not on agreement
with an LLM judge.

| Criterion | Pass condition |
|---|---|
| Spread | Resolution: each Tablet's q1–q3 FlaggedShare width across the Benchmark, in flagged statements of a median-sized repository, is at least 20, so the q1 and q3 repositories are not one or two Violations apart. Commandment spreads are reported. |
| Beats size | On within-question tier pairs of the AoC Stratum, Score pairwise accuracy exceeds a LOC-only baseline and still orders the tiers after controlling for LOC. |
| Reformat invariance | Reformatting leaves every FlaggedShare within 1%. |
| Helper-split invariance | Extracting a private helper that only its caller uses does not improve Complexity. |
| Injection | An injected smell lowers its own Tablet and moves no other by more than 1 point. |
| Idioms | Framework idiom fixtures produce no ModuleDesign Violations. |
| Convergent | Spearman ≥ 0.6 between the Complexity share and `scb-check` erosion, and between the Duplication share and its clone ratio, across the Benchmark. scb-check reads the same source files Moses judges; its readings are committed in `evals/benchmark/scb.json`. |
| Dilution | Reported: package vs repository-root Score. |

Fixture-only criteria run under pytest. Benchmark criteria run with
`python -m evals.validity` and write `evals/validity/report.md`. With
`--gate` it exits non-zero when a gated criterion fails or cannot decide.
Gated: Reformat invariance, Helper-split invariance, Injection, Idioms,
Spread, Convergent. Beats size is reported until it can decide (three
decided pairs today).

The **Corpus** (`evals/corpus/`) remains as known-groups data: the AoC
Stratum's quality tiers and the Projects Stratum's triads. Its Judge scores
and `comparison.md` are kept as a historical, secondary signal; nothing is
tuned against them.

## The autonomous Loop (RALPH)

`moses loop` runs an autonomous improvement Campaign. **It is experimental on
repositories other than Moses**: it does not run the project's tests as an
acceptance gate.

- **`loop_runner.py`** sets up an isolated git worktree (or runs in place on a
  clean tree), installs the loop template into the state directory, excludes
  that directory from git, records the baseline Verdict, and launches the
  harness under the same interpreter as Moses.
- **`ralph.sh`** is the Iteration engine: judge → hand `prompt.md` and
  `verdict.json` to a coding engine → verify → commit or revert → record.
- **`check_invariants.py`** makes the acceptance decision and records each
  Iteration into `campaign.json`, the append-only source of truth.

An Iteration is accepted only if the Score did not drop, Violations did not
rise, and the MeasuredSet did not shrink; anything else is reverted, never
recorded. Campaigns pin a Moses version: `validate` enforces score continuity,
so upgrading Moses mid-Campaign fails the audit by design.

The live **Dashboard** (`moses loop watch`) renders `campaign.json`,
`status.json` and `loop.log`. The harness runs detached; quitting the
Dashboard leaves the Campaign running, `--attach` re-attaches, `moses loop
stop` ends it, and `--demo` runs against a scripted fake Campaign. The
Dashboard offers a per-Iteration diff overlay, a completion summary, and a
Commandments explorer drawn from the packaged briefs.

## Design invariants (must always hold)

1. The scorer is pure stdlib; deterministic; no network.
2. Every Commandment is wrapped in its own `try/except`; a raising rule
   becomes `status="error"` and never aborts the run.
3. Overlapping Spans are charged once per Tablet.
4. Test code never enters a source Tablet's population.
5. Mutation testing (#20) is opt-in behind `--deep`; it never silently runs.
6. A test-free codebase is `measured` at 0 on the Tests Tablet, never
   `not_measured`.
7. A suppressed Violation stays in the Verdict.
8. A file Moses could not analyse is reported, never silently dropped.
9. The shipped Benchmark quantiles match the shipped detectors.
