# Score v3 — Tests Tablet and the Idioms check (plan 2c) Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use tomek-superpowers:build to implement this plan task-by-task.

**Goal:** The **Tests** **Tablet** is measured in the `"v3"` preview, the
**Benchmark** sees each repository's tests, and the **ValiditySuite** gains
the Idioms check.
**Architecture:** #26 gains `detect`: source modules that no test imports, and
test functions that assert nothing. The Tests Tablet already sees the whole
Codebase (`tablets.judge_tablets`). The Benchmark loads a repository's source
path and its test paths into one Codebase. The Idioms check judges hand-written
framework fixtures and expects no ModuleDesign **Violations**.
**Tech Stack:** Python 3.12, `ast`, pytest.
**Design:** `docs/plans/2026-12-11-score-v3-tablets-design.md`
**Depends on:** plan 2b Task 1 (`_import_graph.source_roots`,
`rooted_module_name`, `build_rooted_graph`) and plan 2b as a whole for Task 4.

## Why the Benchmark comes first

`evals/benchmark/build.py` judges `checkout / repo.path`, which is the package
alone (`src/requests`, `httpx`, `django`). The tests sit beside it, in
`tests/`, and are never loaded. Measured on that Benchmark, every repository
has no tests, so the Tests Tablet would score every repository 0 and its
Normalisation would be meaningless. Fixing the input comes before the
detector.

## Decisions taken in this plan

- **A module counts as tested when a test imports it**: directly, or by
  importing from a package a name that the package's `__init__` imports from
  that module (one hop of re-export, so `from requests import Session` tests
  `requests.sessions`). Reaching a module only through other imported
  modules does not count: importing the top package would reach everything.
  Task 2 measures direct-only, one hop and transitive, and reports all three.
- **The Span of an untested module is the module.** Its statements are what
  no test speaks for.
- **The population is every statement of the Codebase, tests included.** A
  Codebase with no tests has every source module flagged and a share of 1.0,
  so it scores 0 on Tests (design invariant 6). Adding tests to a Codebase
  never changes a source Tablet; Task 1 proves it on the Benchmark.
- **#19 Test isolation stays planned and #20 Mutation stays v2-only** in this
  plan; the Tests Tablet is #26 alone until plan 3. Said in the report and in
  `docs/spec.md`.

---

### Task 1: The Benchmark loads tests ✅
**Depends on:** none

**Files:**
- Modify: `src/moses/loader.py` (new optional `include` argument),
  `evals/benchmark/repos.toml`, `evals/benchmark/build.py`
- Test: `tests/unit/test_loader.py`, `tests/unit/test_benchmark_build.py`

- `load_codebase(root, excludes=None, include=None)`: when `include` is given,
  only files under those relative directories are loaded; relpaths stay
  relative to `root`. Validate every `include` entry as `build.py` validates
  `path` today (relative, no `..`).
- `repos.toml`: each repository gains `tests = ["tests"]` (the directories
  that hold its tests; checked by hand against each pinned checkout).
- `build.py`: judges `checkout` with `include=[repo.path, *repo.tests]`.
  `Repo.tests` defaults to `[]`, which keeps the old behaviour.
- Test that matters: a repository judged with its tests has the same
  FlaggedShare on every source Tablet as without them (design: adding tests
  can never dilute a source Tablet). Unit-test it on a fixture; check it on
  the five checkouts (parse only) and report the numbers.
- Module names: with relpaths now starting `src/…`, source Tablets that name
  modules (#8) must use `rooted_module_name`. Verify #8's Violations are the
  same with and without tests loaded.

### Task 2: #26 `untested_module` and `no_assertions` ✅
**Depends on:** Task 1, plan 2b Task 1

**Files:**
- Modify: `src/moses/commandments/c26_test_health.py` (add `detect`; leave
  `evaluate` as it is)
- Test: `tests/unit/test_c26_detect.py`

- `untested_module`: a source module (not `__init__.py` with no statements
  other than imports and `__all__`, not `__main__.py`, not `conftest.py`)
  that no test imports, by the rule above. Span = the whole module, symbol
  `""`. Imports inside test functions and fixtures count;
  `importlib.import_module("literal")` counts; `TYPE_CHECKING` imports do not.
- `no_assertions`: a test function (name starts `test`, in a test file) with
  no `assert`, no `self.assert*`/`pytest.raises`/`pytest.warns`, and no call
  to a helper in the test files whose name starts `assert` or `check`. Span =
  the function.
- `None` when the Codebase has no source files and no test files; a Codebase
  with source and no tests returns every source module flagged.
- Tests must cover: relative imports from a test package; `src/` layout; one
  hop of re-export counts and two do not; an untested module with a tested
  sibling; a tests-only tree; a test-free tree (share 1.0, Tablet score 0).
- Measure on the five checkouts with tests loaded: hit counts, share, and
  the three definitions of "imported" side by side. On Moses itself, compare
  against coverage if `coverage` is installed in `.venv` (run Moses' own
  suite only — never a checkout's): a module the detector calls tested whose
  functions coverage never enters is a false negative; report the count.

### Task 3: Gaming pins ✅
**Depends on:** Task 2

Extend `tests/unit/test_adversarial_gaming.py`: a test file that imports
every module and asserts `True` clears `untested_module` (accepted residual,
pinned, the same as v2's padding residual); a test with no assertion is still
flagged; deleting the tests drives the Tablet to 0, never to not measured.

### Task 4: The Idioms check ✅
**Depends on:** plan 2b

**Files:**
- Create: `evals/validity/fixtures/idioms/*.py` (written here, from the
  frameworks' documented patterns; nothing copied from the checkouts)
- Modify: `evals/validity/checks.py` (`idioms`, in `ALL_CHECKS`)
- Test: `tests/unit/test_validity.py`

Fixtures, one file each: a Django model with `Meta` and a manager; a
Django admin registration; a DRF-style serializer with `Meta`; a Pydantic
model with `model_config`/`Config`; a FastAPI router with `Depends`; a Flask
blueprint; SQLAlchemy declarative models; a click group with commands;
pytest fixtures in a `conftest.py`; a dataclass and an Enum; a Protocol with
two implementations; an ABC with two subclasses; an exception hierarchy of
three levels; a `TypedDict`. The check passes when the ModuleDesign Tablet
has no Violations on any of them; its rows name each fixture and any
Violation found. If a fixture is flagged, the rule is fixed (with a unit
test) or the fixture's Violation is listed as a known limit in the report.
Gate it only if every fixture passes.

### Task 5: Rebuild, verify, report ✅
**Depends on:** all

- Rebuild the Benchmark from the cache:
  `.venv/bin/python -m evals.benchmark.build`.
- `.venv/bin/python -m pytest tests -rs`;
  `PYTHONPATH=src:. .venv/bin/python -m evals.validity`.
- v2 Verdicts byte-identical on the plan 2a trees.

Success criteria:

1. #26 `detect` returns Violations; the Tests Tablet appears in the `"v3"`
   preview and in the terminal table.
2. Loading tests leaves every source Tablet's share unchanged on the five
   checkouts.
3. A test-free Codebase scores 0 on Tests; a tests-only one is measured.
4. Idioms check: every fixture clean, or each failure listed with its cause.
5. Full suite green; v2 unchanged.

### Task 6: The Tests population ✅
Found at review by the lead: with test statements in the Tests population,
test volume diluted the share (fastapi 0.006 with 15 of 47 modules
untested). Every Tablet's population is now the source; a test file whose
tests all assert nothing speaks for nothing (`docs/lessons.md`).

## Review
- [x] Code review requested
- [x] All feedback addressed
- [x] Final verification passed

Built by one implementer (`0dec18c..4ff9374`); the lead re-ran the suite and
the v2 identity check, decided the population question and fixed it
(Task 6). Verified at the Task 6 commit: `pytest tests -rs` 912 passed,
1 skipped; v2 identical to the source before plan 2a on six trees;
ValiditySuite: Helper-split, Reformat invariance (0.000), Injection (8 of
8) and Idioms (14 of 14) pass. Source Tablet shares are identical with and
without tests loaded on the five seed repositories.

## Findings for plan 3

- **Test detection by directory name misclassifies library code.**
  `SourceFile.is_test` treats any file under a directory named `test` as a
  test: `django/test` (Django's testing framework), `mitmproxy/test`,
  `strawberry/*/test`. Plan 4's `[tool.moses] tests` setting must let a
  repository say where its tests are, and the Benchmark entries should set
  it.
- **#26 cost.** On django, #26's `detect` takes 13–15 s; `judge_tablets`
  with tests loaded 98 s (72 s without). The 80-repository build will feel
  it; plan 4's CodeIndex.
- **Names re-exported through a sub-package** (httpx `_transports.*`) are
  missed by one hop; chasing a name to its definition would fix it.
- **Modules loaded by dotted strings** (django: 81 locale formats, 53 db
  backends, 20 management commands) read as untested. Counting dotted
  strings in tests cleared only 18 of 257.
- **Idioms known limit:** a click group or router imported from another
  module still puts its handlers on #1's surface.
- **#19 Test isolation stays planned and #20 Mutation v2-only**: the Tests
  Tablet is #26 alone.
