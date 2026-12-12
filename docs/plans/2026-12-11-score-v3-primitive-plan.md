# Score v3 — the primitive (plan 4) Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use tomek-superpowers:build to implement this plan task-by-task.

**Goal:** Moses can be pointed at an unfamiliar Python repository, configured
from that repository, and used as a gate: `moses.judge`, `moses.compare`, a
`[tool.moses]` table, Suppressions, git-aware discovery, `--fail-under`, and a
django-sized repository judged in under a minute.
**Architecture:** One parse and one structural index per file (`CodeIndex`)
shared by every Commandment. Configuration is discovered upward from the
judged path. `compare` matches Violations by **Fingerprint** and reports a
**Delta**. The CLI is a thin layer over `judge` and `compare`.
**Tech Stack:** Python 3.12, `ast`, `tomllib`, click, git (for discovery).
**Design:** `docs/plans/2026-12-11-score-v3-tablets-design.md`, "The
primitive".
**Depends on:** plan 3 Task 6 (the v3 Score and Verdict schema version 2).

## Decisions taken in this plan

- **The repository says where its tests are.** `[tool.moses] tests` (globs)
  replaces the directory-name guess when present. The guess (`test_*.py`,
  `*_test.py`, a `tests` or `test` directory) stays the default; it
  misclassifies library code such as `django/test` (plan 2c findings).
- **YAML configuration is removed.** One format: TOML, in `pyproject.toml`
  (`[tool.moses]`) or `moses.toml`. Unknown keys are errors naming the key
  and the file.
- **Optional Tablet weights are left out.** The design allowed them; nothing
  so far asks for them, and they make Scores incomparable between
  repositories. Recorded as a decision; revisit after the pilot.
- **`compare` works on saved Verdicts.** `moses compare BEFORE.json
  AFTER.json`. Judging a git ref directly (`--base origin/main`) is a pilot
  convenience left to plan 5's guide as a two-command recipe.
- **Grade-based exit codes are removed.** `judge` exits 0 unless
  `--fail-under` is breached (1) or usage is wrong (2).

---

### Task 1: CodeIndex ✅
**Depends on:** none

**Files:** Create `src/moses/code_index.py`; modify `_ast_helpers.py`
(`parse_file`, `iter_functions`, `iter_classes`, `statement_lines` read the
index), every detector that re-walks trees where the profile shows cost
(plan 2b review: `iter_functions` about 1.2 s per call on django; #22's
extra walks; #2's per-class walks; `statement_share` per row); Test
`tests/unit/test_code_index.py`.

- Per SourceFile, computed once and cached on the Codebase: the tree, its
  functions and classes with qualified names, imports, statements, comments.
- Golden test before any change: the full Verdict (every Violation, every
  share) on the five seed checkouts is recorded, and must be byte-identical
  after; the speed-up is only accepted with it.
- Target: the django package with its tests judged in under 60 s (98 s at
  the end of plan 2c). Report the profile before and after.

### Task 2: `[tool.moses]` ✅
**Depends on:** none

**Files:** `src/moses/config.py`, `cli.py`; delete the YAML path and the
`pyyaml` dependency if nothing else uses it; Test
`tests/unit/test_config_discovery.py`.

- Discovered upward from the judged path: the first `pyproject.toml` with a
  `[tool.moses]` table, or `moses.toml`. `--config FILE` overrides.
- Keys: `source` (globs, default everything), `tests` (globs, default the
  guess), `exclude` (globs), `disable` (Commandment numbers),
  `[tool.moses.rules.CNN]` with `RuleConfig` field overrides (type-checked
  against the dataclass). Unknown keys and unknown fields are errors that
  name the key and the file.
- The Verdict records the config file used and a hash of its content (part
  of comparability in Task 5).
- Judging a path inside the project (`moses judge src/pkg`) still finds the
  project's tests: `tests` globs resolve from the project root (the
  directory holding the config, else the git root), and the test files they
  match join the Codebase as tests. Today Moses judged as `src/moses` scores
  65.2 with Tests 0, and 78.0 with its `tests/` (plan 3 verification). When
  no test file is found the terminal and HTML reports say so next to the
  Tests Tablet.
- With `tests` declared, only matching files are tests: renaming
  `pkg/bad.py` to `pkg/bad_test.py` no longer hides it from the source
  Tablets. `test_renaming_a_flagged_module_as_a_test_is_a_known_residual`
  in `tests/unit/test_adversarial_gaming.py` becomes a test that the
  declared configuration closes the residual (the undeclared default keeps
  the guess and stays a pinned residual).

### Task 3: Discovery ✅
**Depends on:** Task 2

**Files:** `src/moses/loader.py`; Test `tests/unit/test_discovery.py`.

- Inside a git work tree: tracked and untracked-but-not-ignored files
  (`git ls-files --cached --others --exclude-standard`), never ignored ones.
  Outside git: today's walk.
- Default excludes: migrations (`*/migrations/*.py`), vendored trees
  (`vendor`, `_vendor`, `third_party`, `site-packages`), generated files
  (`*_pb2.py`, `*_pb2_grpc.py`, and a first-five-lines marker such as
  "generated by" / "DO NOT EDIT").
- Files skipped for syntax or encoding errors, and files excluded as
  generated, are listed in the Verdict's `skipped_files` with the reason
  (design invariant 8).

### Task 4: Suppressions and `strict_score` ✅
**Depends on:** none

**Files:** `src/moses/models.py`, `tablets.py`, `engine.py`; Test
`tests/unit/test_suppressions.py`.

- `# moses: ignore[C30]` (several numbers allowed, `C30,C2`) on the first
  line of a Violation's Span or on the line above it marks it suppressed.
  `# moses: ignore` without numbers is an error reported in the Verdict, not
  a blanket suppression.
- Suppressed Violations stay in the Verdict, flagged; they leave `score` and
  count in `strict_score`.
- A suppression that suppresses nothing is reported (stale suppressions rot).

### Task 5: `judge`, `compare`, `Delta` ✅
**Depends on:** Tasks 2, 4

**Files:** `src/moses/__init__.py` (exports `judge`, `compare`, `Config`,
`Verdict`, `Delta`), `src/moses/compare.py`, `models.py`
(`Verdict.from_dict`); Test `tests/unit/test_compare.py`.

- `Delta`: new, fixed and persisting Violations by Fingerprint; per-Tablet
  score and share movement; population change (statements); `comparable`
  with reasons (Moses version, Benchmark signature, enabled set, config
  hash, judged scope).
- Tests: a line shift creates no new Violation; renaming a function moves
  its Violations (documented); a changed enabled set is not comparable.

### Task 6: The CLI ✅
**Depends on:** Task 5

**Files:** `src/moses/cli.py`; Test `tests/integration/test_cli.py`.

- `moses judge PATH [--json F] [--html F] [--fail-under N] [--config F]`:
  exit 0, 1 when the Score is under N, 2 on usage errors or when nothing is
  measured. The Grade-based exit codes pinned in `tests/integration/
  test_cli.py` (review fix 91699b9) are replaced by these.
- `moses compare BEFORE AFTER [--json F]`: exit 1 when Violations are new or
  a Tablet's score is worse, 0 otherwise; prints the Delta; refuses (exit 2)
  when not comparable unless `--force`.

### Task 7: End to end on a service-shaped fixture ✅
**Depends on:** Task 6

**Files:** `tests/fixtures/service/` (a small FastAPI-style service: app
factory, routers, a repository layer, settings, tests, a `pyproject.toml`
with `[tool.moses]`); Test `tests/integration/test_e2e_service.py`.

- Judge it; apply a change that adds a swallowed failure and a clone; judge
  again; `compare` reports exactly those as new and the right Tablets as
  worse; suppress one and the strict Score still sees it.

## Review
- [ ] Code review requested
- [ ] All feedback addressed
- [ ] Final verification passed

## Findings for plan 5

Carried from plan 3: `moses prompt N` has no brief for #4, #19, #27, #30,
#32–34; pinning `mutmut<3` in the `mutation` extra needs a networked
re-lock, and #20 has not run against a real mutmut; Beats size cannot
decide on 24 AoC pairs.

Filled in at verification.
