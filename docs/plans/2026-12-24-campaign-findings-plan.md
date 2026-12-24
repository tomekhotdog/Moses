# Campaign findings: #26 indirect cover, #33 dead code for applications, the deletion gate, lock-in guide

> **For Claude:** execute with tomek-superpowers:build, one implementer at a time.

**Goal:** act on a 2026-12-21 study of a Moses campaign (107 pull requests) on an
AI-generated service repository: stop #26 sending agents to write tests for
modules already covered, let #33 find dead code that tests keep alive, check that
`compare` lets dead code be deleted, and tell a team how to keep a campaign's gains.

**Evidence (anonymised; the study itself stays private):**
- Six of the 107 pull requests added direct tests for modules already reached
  through a route or a facade. Coverage would not have flagged them; they answered
  #26's import-based `untested_module`.
- Features scaffolded with tests and never wired in (a metrics module of 240
  source lines with 589 test lines, an alert path, a runtime module) looked alive
  because tests used them. vulture over source with tests excluded found 17 such
  symbols; a check for package modules nothing imports listed 7 (2 legitimate: a
  version file, a test fake). Moses found none of them: #33 judges private names only.
- The campaign left six dead public wrapper methods it "could not delete under the
  compare gate" (it ran 14-16 December, possibly on a version before the HeldScore).
- Stock linter rules (ruff, pyright, pylint) would have kept out 59 of the 107
  problems, but they were switched off, set to warning, or not run on `scripts/`.

**Benchmark:** Tasks 1 and 2 change signed sources. The implementer does not
commit; the controller rebuilds (`python -m evals.benchmark.build --jobs 4`, the
checkouts are cached), explains every moved share repository by repository, and
commits code and data together.

---

### Task 1 ✅: #26 — a module folds into its sole importer; re-exports are followed to the end
**Depends on:** none

**Files:** `src/moses/commandments/c26_test_health.py`, `tests/unit/test_c26_detect.py`,
`tests/unit/test_adversarial_gaming.py` (pins), `docs/commandments/26-test-health.md`,
`docs/lessons.md` (`[decision]`).

**Behaviour:**
1. *Sole importer.* After the directly tested set is known, repeat until nothing
   changes: a non-test module whose importers — the non-test modules other than
   package `__init__` files that import it at run time (`rooted_imports`, so not
   under `TYPE_CHECKING`) — are exactly one module, and that module is tested, is
   tested. This mirrors #12's helper folding: a module only one module uses is
   that module's helper (a router module wired into the app factory, a core module
   behind one facade). Package `__init__` files are left out as importers because
   importing a package must keep testing nothing but it (existing pin); names
   taken through a package are the re-export rule's job.
2. *Re-export chains.* Replace "one hop only": when a test takes `name` from module
   M and M imports `name` from another module of the Codebase, follow the chain
   (any module, not only package `__init__`s, cycle-safe) to the module that defines
   `name`; every module on the chain is tested.
3. Unchanged: importing a package tests the package only; idle test files speak
   for nothing; `no_assertions`; a Codebase without tests flags every module.

**Tests (write first, see them fail):**
- `app.py` imports `routes_users` (only importer) and a test imports `app` →
  `routes_users` not flagged. A module imported by two non-test modules, one tested
  → still flagged. A chain `app → a → b` (each sole importer) → both tested.
- The sole importer is untested → the helper stays flagged.
- A package `__init__` that imports `pkg.sub` and a test doing `import pkg` only →
  `pkg.sub` still flagged (keep/extend the existing gaming pin).
- Re-export: test does `from pkg import f`; `pkg/__init__` has `from .mid import f`;
  `mid` has `from .core import f`; `core` defines `f` → `mid` and `core` tested.
- An idle test file (no asserting test) importing `app` → nothing it reaches is tested.
- Add a pin in `test_adversarial_gaming.py`: one asserting smoke test of `app`
  clears every module only `app` imports — an accepted residual, same shape as
  "a test of `assert True` that imports every module".

**Then:** update the #26 docstring and doc (what is flagged / what is missed),
add `[decision] #26 folds a module into its sole importer (2026-12-24)` with the
evidence and the rejected alternatives (full transitive closure: one import of the
app would clear every module; reading a coverage file: an artefact outside the
tree, easy to forge). Run the full suite (the Benchmark signature test is expected
to fail, nothing else) and the validity gate.

### Task 2 ✅: #33 — `application = true` flags public names and modules no source uses
**Depends on:** Task 1 committed (one rebuild per detector change)

**Files:** `src/moses/commandments/c33_dead_code.py`, `tests/unit/test_c33_detect.py`,
`docs/commandments/33-dead-code.md`, `docs/language.md` (**Application** setting),
`docs/lessons.md` (`[decision]`), README "Configure it" (one line), the #33 brief
for `moses prompt` if one exists.

**Behaviour:** `RuleConfig.application: bool = False` (comment: an application's
public names have no callers outside the Codebase; a library's do, so the default
is off). With it on, two more reasons, both over non-test files, references
counted from non-test files only:
- `unused_public`: a module-level public (not `_`, not dunder) function or class,
  undecorated, that no non-test file refers to outside its own definition (same
  reference counting as `unused_private`: names, attributes, imports, short
  strings — so `__all__` and `getattr(m, "name")` count). Also a public,
  undecorated, non-dunder method of a class with no base other than `object`,
  whose name no non-test file reaches (attribute, name or short string) outside
  the method itself; skip methods of a class already flagged. Span: the
  definition; detail `tests`: how many references tests make (so "kept alive by
  tests" is visible). Words in `pyproject.toml`/`setup.cfg` at the Codebase root
  count as references (console-script entry points).
- `orphan_module`: a non-test module inside a regular package (its directory has
  `__init__.py`), not `__init__.py`/`__main__.py`/`conftest.py`, without an
  `if __name__ == "__main__":` block, that no other non-test module imports at run
  time and whose dotted name no short string in a non-test file (nor the root
  `pyproject.toml`/`setup.cfg`) contains. Span: the module, line 1 to the end of
  its last statement.

Default off: on the Benchmark nothing may move (the rebuild must show zero moved
shares; only the signature changes).

**Tests (write first):** each reason positive (a function only a test calls is
flagged with `tests=1`); negative (used by source; decorated; in `__all__`;
named in an entry-point string in `pyproject.toml`; a method of a subclass);
off by default (same source, default config → neither reason); orphan module
negatives (imported lazily inside a function; `__main__` guard; named in a string
like `"pkg.plugins.slack"`; a module outside any package such as `scripts/x.py`).

### Task 3 ✅: `compare` lets a dead wrapper be deleted
**Depends on:** Task 1 (the sole-importer rule may be what resolves it)

Reproduce with a fixture through `moses.judge` + `moses.compare`: a service module
with a class whose public method only wraps a private one (`poll_all_inner` →
`_poll_all_inner`) and a test that calls the wrapper; the after tree deletes the
wrapper and that test, other tests stay. Variants: (a) other tests still import the
module; (b) the deleted test was the module's only importer, but the module's sole
importer is tested; (c) the wrapper was the module's last public use. Expected:
`compare` exit 0 for (a), (b) and (c) — deleting dead code makes nothing worse. If a
variant fails, find the root cause (`debug`), fix it, and pin it in
`tests/unit/test_compare.py` / `test_cli.py`. Record what was found below.

### Task 2b ✅: #30 — a forwarding method does not count towards a TinyClass's named methods
**Depends on:** Task 2 (shares its rebuild)

Found by Task 3. `_is_function_in_disguise` in `c30_pattern_parsimony.py` counts
every named method; a public method that only forwards to another method on
`self` (what #3 flags as `pass_through`) lifts a one-method class over
`tiny_method_max`. Deleting that dead forwarder then makes `tiny_class` appear as
new, so `compare` fails a pure deletion; and adding a forwarder hides a whole-class
#30 Violation behind a two-statement #3 one (a gaming route). Fix: a method whose
body only returns or calls another method on `self` does not count as named.
Remove the `xfail` from `test_deleting_a_pass_through_that_hid_a_tiny_class_makes_nothing_worse`;
add a #30 unit test and a gaming pin. Not in scope: `_changes_instance` sees only
assignments, so `self._seen.append(x)` reads as stateless (recorded, not fixed).

### Task 4 ✅: guide — lock in a campaign
**Depends on:** none

`docs/guides/lock-in.md`: after a Moses campaign, switch on the stock rules the
campaign left at zero findings, so the gains stay without Moses in the loop. A
table: Moses Commandment/reason → nearest stock rule (ruff/pyright/pylint/vulture),
whether it is precise or a threshold, and the threshold Moses's Budget suggests
(e.g. `PLR0915 max-statements` from #11). Include: gate every directory Moses
judges (`scripts/` too); warnings nobody reads are rules switched off (make them
errors); `enableTypeIgnoreComments = false` under pyright; `# noqa` must name a
rule; ratchet the rules that still have findings. Plus
`docs/research/2026-12-21-campaign-categories.md`: the nine categories with counts
and guard classes, anonymised (no repository, organisation, path or person names).
Link both from README "Docs" and AGENTS.md.

## Review
- [x] Code review requested (each of Tasks 1, 2 and 2b had a spec pass and a code-quality pass)
- [x] All feedback addressed (Task 2: the project-file reader no longer follows links out of the tree; application mode moved to its own module)
- [x] Final verification passed (1,299 passed, gate exit 0, lock in step)

## Findings
(Filled in from real runs as each task completes.)

- Task 1 (d9d2539): the rebuild ran twice, giving byte-identical shares. 77 of 80 repositories moved, all in Tests/#26 only, and every share went down. The median Tests share fell from 0.215 to 0.170. The largest moves come from modules that exactly one tested module loads: astroid's 55 brain plugins, synapse's 90 config modules, keystone's 43 API resources and mitmproxy's 24 contrib parsers. jumpserver, patchwork and radicale did not move. Moses on itself went from 80.1 to 80.5.
- Task 3 (110b94a): deleting a dead wrapper with its test passes `compare` with exit 0, whether another test still imports the module (a), only its tested sole importer reaches it (b), or the wrapper was its last public method (c1). In (a) and (b) the Score fell while the HeldScore rose. Variant (c2), where the wrapper is one of only two named methods, fails: #30 `tiny_class` appears (Task 2b). Variant (d), a module with two importers that loses its only direct test, fails with #26 `untested_module`. That failure is correct; retargeting the test at the real method passes.
- Task 2: `application = true` adds `unused_public` and `orphan_module` (now in `_dead_code_public.py`). Root launch files (Dockerfile, Procfile, compose files, Makefile, tox.ini, setup.py/cfg, pyproject) count as references, and framework-loaded file names (Django, Celery, migrations) are never orphans. Reviewers asked for links out of the tree not to be read. On Moses itself application mode finds 5 dead public names: 2 used only by tests and 3 unused. `Codebase.set_aside_tests` keeps the test files `without_tests()` drops, as evidence for the `tests` detail.
- Task 2b: #30 no longer counts a forwarder to a sibling method. #3's pass-through test is now `forwarded_call` in `_ast_helpers`, with unchanged behaviour. The compare xfail passes.
- Rebuild for Tasks 2 and 2b, done twice (before and after the review's docstring and import fixes): 0 shares moved in all 80 repositories both times. #33 is off by default, and no Benchmark class has a TinyClass hidden by a forwarder.
- Not fixed, recorded: #30's `_changes_instance` sees only assignments, so `self._seen.append(x)` reads as stateless.
