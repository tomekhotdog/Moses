# Lessons

Practical notes accumulated while building and running Moses. These are the
non-obvious things worth remembering.

## Scoring design

- **Average over enabled, measured rules only.** Never let a disabled or
  unmeasured rule contribute a free 100 — that would let anyone inflate the
  Score by turning rules off. Both the numerator and denominator must exclude it.
- **Small codebases distort per-kLOC and percentile metrics.** A 30-line file
  with one magic number scores terribly on a per-1000-LOC curve. Tests on tiny
  fixtures should compare *relative* metrics (bad worse than good) rather than
  absolute thresholds.
- **Some metrics are not monotonic across "good" and "bad" fixtures.** Deep
  modules (#1) rewards lots of implementation behind little API, so a large messy
  file can legitimately out-score a tiny clean one. Don't force every rule into a
  "bad < good" test; assert on the behaviour the rule actually measures.

- **[decision] Score v3 replaces Weights, γ and per-rule curves with FlaggedShare
  per Tablet, normalised against a Benchmark (2026-12-11).** Evidence: on
  requests, httpx, flask, fastapi and django, 12 of 28 rules read ~100 and the
  Score sat in a 71–82 band; means dilute (fastapi repo root +7.6 over its
  package); one branchy function was charged by #11, #12, #14 and #31. The union
  of Spans charges overlap once, the Benchmark sets the scale, and the Score is
  the plain mean of Tablets. Scores are not comparable with v2. Do not
  reintroduce per-Commandment weights or hand-set curves; entries below that
  mention Weights describe the pre-v3 engine. Design:
  `docs/plans/2026-12-11-score-v3-tablets-design.md`.
- **[decision] The ValiditySuite, not agreement with the Judge, is Moses'
  evidence.** Weight calibration moved held-out agreement from 0.816 to 0.816,
  on single-file AoC scripts that never exercise #4, #8, #19, #20 or #28, against
  one unrecorded single-shot LLM judge. A Score must beat a plain-LOC baseline,
  survive metamorphic transforms and agree with an independent metric
  (`scb-check`). Judge scores stay as history; nothing is tuned against them.
- **[decision] Size is counted in statements, never in lines (2026-12-11).**
  The design had line-based FlaggedShares and mass `CC·√SLOC`; its own Reformat
  invariance criterion (1%) cannot hold for either. Measured on the corpus:
  mass by lines moved up to 0.035 under `ast.unparse`, and a line-based Hygiene
  share moved 0.093 when twenty comment lines were removed. Lines also let a
  share be diluted by wrapping, comments and docstrings, which is what an agent
  told to raise the Score would do first. So: FunctionMass is
  `CC·√statements`, and every other Tablet's share is flagged statements over
  statements (`tablets.statement_share`). A compound statement counts by its
  header; docstrings are not counted; a Span lying wholly in comments is
  charged one statement per comment line, and an unflagged comment weighs
  nothing, and a comment inside code another Span already flags is not charged
  again. A rule's Budget must be in statements too: #11 flagged above 50
  lines, and re-printing `report/html.py` moved its Complexity share by 0.904;
  #11 now flags above 25 statements (about as many functions as 50 lines did;
  fastapi has 77 functions over 50 lines that are under 15 statements). After
  the change Reformat invariance reads 0.000 over 105 files (the corpus and
  Moses' own source) under four transforms. Still in lines, for plan 2b: #1
  and #26. Cost: shares are no longer "share of lines" as SlopCodeBench
  reports them; the Convergent criterion is a rank correlation and does not
  need them to be. The reformat check disables #17 and #34, because its
  transforms delete and add comments and a deleted flagged comment is a real
  change.
- **[decision] Preview-only Commandments live in `PREVIEW_COMMANDMENTS`
  (2026-12-11).** #32, #33 and #34 were minted for Score v3 and #4 was never in
  the v2 enabled-set. They are kept out of `ALL_COMMANDMENTS`, `DESCRIPTIONS`
  and `WEIGHTS`, and `Config.detects()` lets the Tablets run them, so the v2
  Score cannot move while v3 is a preview. Plan 3 folds the two lists together.
- **[decision] The v3 detector of #7 does not flag missing docstrings
  (2026-12-11).** On the 24 corpus pairs it flagged the clean tier 76 times and
  the primitive tier 54, and with it the Hygiene Tablet ordered the tiers at
  chance (12 right, 12 wrong); without it 16 right, 4 wrong. A rule that
  demands a docstring on every public name rewards docstrings that repeat the
  name, the padding #34 exists to flag. The v2 `evaluate` still counts them.
- **[decision] #6 treats a declared `None` return as a contract
  (2026-12-11).** The design said "flag mixed None/value returns". Every one of
  the seven hits on the clean tier was a function annotated `-> X | None` with
  a docstring saying when; the primitive tier had none. A function is flagged
  for returning None on some paths only when its annotation does not say so
  (no annotation, or one without `None`/`Optional`). `-> Any` is still flagged.
  Review added two exemptions with the same reasoning: `if <parameter> is
  None: return None` passes a missing argument through, and `raise error` of a
  name the function bound is not a new kind of failure. Known limit: a
  function that falls off its end without `return` is not seen as returning
  None. On unannotated code the rule still fires often (django: 188).
- **[decision] In #18 `None` and a bool are answers, not stand-ins
  (2026-12-11).** The design said "handlers that return a literal". Sampled on
  the seed repositories, 23 of 24 such handlers were predicates and lookups
  (`except OSError: return False` in `is_ipv4_address`, `except DoesNotExist:
  return None`): the caller can tell the answer from a value. Only a string, a
  number or an empty container stands in for a result, and only those are
  `returns_default`. A broad handler is not flagged when it re-raises, ends
  the program, or hands the exception on to something other than a log
  (`errors.append(e)`). Known limits: `contextlib.suppress`, and a narrow
  handler that only `continue`s, are not flagged.
- **[decision] Clones are sought inside functions, and callee and attribute
  names are part of a Clone's shape (2026-12-11).** Abstracting every
  identifier (classic Type-2) made runs of `self.a = a` and
  `parser.add_argument(…)` Clones of themselves, and module-level tables
  Clones of each other. Kept: structure, operators, attribute names, names of
  called functions, keyword names. Dropped: variable and parameter names,
  string and number literals, annotations, docstrings. A run that repeats one
  simple statement shape is not a Clone. Minimum size 30 syntax nodes (about a
  six-statement function); at 30 and at 40 every sampled hit on the five seed
  repositories was a real duplicate (sync/async twins, repeated route
  methods). Known limit: module-level scripts are not searched.
- **[decision] #33 flags an unused parameter only where the function owns its
  signature (2026-12-11).** Flagging every unread parameter of a module-level
  function was mostly wrong on the seed repositories: click callbacks, signal
  receivers and exception handlers must take what their caller passes. The
  rule now requires that the Codebase calls the function by its plain name
  and never hands it on as a value or reaches it as an attribute (a method of
  the same name made mod_wsgi's `check_password(environ, …)` look called);
  methods, nested, decorated and stub functions are exempt, and a function
  that only returns a constant is a stub (the null twin of a real
  implementation). What is left is rare (django 2, fastapi 3, requests 1).
- **[decision] #34 calls a comment a restatement only if it narrates
  (2026-12-11).** A comment restates when it has a verb of narration ("set",
  "return", "create"…) and every other content word is one of the next
  statement's names. Without the verb requirement a fifth of the hits on the
  seed repositories were labels for a group (`# Aggregates`, `# server
  errors`), which name things and narrate nothing. Words inside string
  literals do not count as names. A banner is a rule of punctuation that opens
  or closes the comment, so tables and links are not banners.
- **[decision] In #7 setting an object up is wiring and running it is work
  (2026-12-11).** A module-level call is exempt from `import_side_effect` when
  it registers something (`register*`, `connect`, on any receiver) or calls a
  set-up method (`add*`, `include*`, `set*`, `mount`, `configure`, `install`)
  on a name the module itself assigned or defined. `app.run()`,
  `conn.execute(…)` and `thread.start()` stay flagged. Exempting every method
  call on a module-made object, the first version, let those through.
- **[decision] A Span covers the evidence of a smell, not its container
  (2026-12-11).** Measured on the seed repositories: with class-wide and
  module-wide Spans the ModuleDesign share was 0.26–0.44, and dropping every
  Violation longer than 100 lines took it to 0.02–0.16; in requests, without
  #2 it fell from 0.368 to 0.051. The share was reading "has a big class".
  Now #8 spans import statements, #2 the statements of an over-coupled class
  that use imported names, #29 the `class` statement, #1 the public
  signatures of a shallow module, and smells of a signature (#5, #27, #28)
  the `def` statement. ModuleDesign reads 0.08–0.11. Whole small units (#21
  incohesive classes, #30 function-in-disguise classes) stay whole. A Span
  may carry a column to name one of several statements on a line: without it
  `elif y==4: v=a` moved Clarity by 0.061 under re-printing.
- **[decision] Classes are matched by module and qualified name
  (2026-12-11).** `ClassIndex` resolves names and annotations through each
  file's imports; the bare-name matching of v2 merged every `Meta` and every
  `Node`. Module names come from the source root, the directory above the
  outermost package on a path ("nearest directory without `__init__.py`"
  broke on flask's `sansio`, a plain directory inside a package). Imports
  under `TYPE_CHECKING` make no edge. On django the rooted ImportGraph has
  3,080 edges against the 254 of v2's path-named one.
- **[decision] #21 judges only classes whose state it can see
  (2026-12-11).** As planned it flagged 82 of 188 judged django classes,
  mostly base classes with hooks, accessor bags and mixins. It now leaves out
  classes with a base other than `object`/`Generic` (inherited state is
  invisible; 83% of django's classes), abstractions, methods that never touch
  `self`; ties a method that uses `self` whole to every other; treats a plain
  accessor as its attribute; and treats attributes `__init__` derives from
  one argument (the argument itself or a call over it, not an attribute of
  it) as one state. Known cost: it judges few classes on framework code.
- **[decision] #30 `tiny_class` is the "stop writing classes" shape
  (2026-12-11).** "≤ 1 non-dunder method" flagged 890 django classes, 405 of
  them in de-facto abstract chains; a first narrowing still sampled 2–3 real
  of 8. It now flags only a class whose `__init__` stores its arguments and
  whose one other method changes no state, with no other dunder, base,
  subclass or annotation asking for it. On the five seed repositories it
  flags nothing; on the Corpus it flags two genuine cases. Precision over
  recall, deliberately: a class that parses in `__init__` and then has one
  `run` (a real disguised function) is missed.
- **[decision] #27 judges unannotated code; primitive obsession needs two
  primitive parameters (2026-12-11).** The v2 gate returned "not measured"
  when nothing was annotated, so deleting annotations escaped the rule; the
  design says unannotated public parameters are flagged. `primitive_signature`
  flags a function with more than `primitive_budget` (1) parameters typed with
  a Primitive; a return type alone never does (`part_one(text: str) -> int`
  is the domain of a puzzle, not an obsession). On the Corpus #27 orders 16
  pairs right, 5 wrong.
- **[decision] Provisional Clarity Budgets (2026-12-11).** #5 flags four or
  more required parameters (at three it ordered Corpus pairs 2 right, 7 wrong:
  clean solutions split work into three-parameter functions). #23 flags a
  local whose live range covers more than 10 statements (`long_lived_local`);
  "first read more than 10 statements after binding" ordered 19 right, 1
  wrong against 23 right, 1 wrong. Plan 3 sets every Budget from the
  Benchmark.
- **[decision] The Benchmark judges each repository with its tests
  (2026-12-11).** It judged the package path alone, so every repository read
  as untested. Each entry now lists `tests` directories, loaded with the
  package (`load_codebase(include=…)`). Loading them leaves every source
  Tablet's share and every Violation identical on the seed repositories.
- **[decision] The Tests Tablet is shared over the source (2026-12-11).** With
  test statements in its population, fastapi (15 of 47 modules untested, 85%
  of its statements tests) read 0.006. A module counts as tested when a test
  file imports it, directly or through one re-export by a package `__init__`
  (star imports followed: httpx star-imports its submodules); transitive
  reach would make importing the top package test everything. A test file
  whose tests all assert nothing tests nothing; a file with no tests
  (`conftest.py`, helpers) still counts. Accepted residual, pinned: one test
  that imports every module and asserts `True` clears the Tablet. Known
  misses: modules loaded by dotted strings (django's locale formats, db
  backends, management commands) and names re-exported through a
  sub-package. (Amended 2026-12-24: re-exports are followed to the end and a
  module folds into its sole importer; see Rule implementation.)
- **[decision] A test asserts through helpers (2026-12-11).** `no_assertions`
  accepts a call to a test-file helper that asserts or is named `check*`;
  with `check*` alone, 8 of flask's 10 and 259 of django's 615 hits were
  tests asserting through helpers. Helpers are matched by name across test
  files, so a same-named helper elsewhere can hide a real hit.
- **[decision] A handler registered on a module's own object is no public
  surface (2026-12-11).** `@router.get`, `@cli.command()` and `@bp.route`
  functions are reached through the framework, not called; counting them made
  #1 flag the FastAPI and click idiom fixtures as shallow modules.
- **[decision] Namespace packages resolve (2026-12-12).** Many services
  have no `__init__.py`; Moses then saw their tests import nothing and
  scored Tests 0. Every module keeps its rooted name as its identity and
  also answers to one name per directory between its root and the top of
  the Codebase (`app/core.py` is `core` and `app.core`; `src/app/core.py`
  also `src.app.core`), for #8, #26 and the ClassIndex. Accepted risk: a
  directory such as `examples/flask/` could answer to a real package's name
  (`flask.app`); no Benchmark repository showed it. On the Benchmark only
  poetry (whose `src/poetry` is a namespace package: Tests 0.99 → 0.18) and
  addons-server moved.
- **[decision] The Loop refuses an Iteration that suppresses more
  (2026-12-12).** Judging by `strict_score` makes a suppression worth
  nothing; refusing an Iteration whose suppressed count rises keeps the
  agent from committing suppressions at all. Removing one is allowed.
- **[decision] Suppressing is never fixing (2026-12-12).** A Delta lists a
  newly suppressed Violation under `suppressed`, not `fixed`; removing a
  suppression makes it `new`. The Loop judges by `strict_score` and the
  Benchmark records strict shares (it ignores a repository's own
  suppressions), so a Suppression can lower neither a gate nor the
  quantiles. A suppression comment above a definition's decorators reaches
  its `def` or `class` line.
- **[decision] The Benchmark is judged as users are judged (2026-12-12).**
  The build loads every checkout through the same discovery and
  configuration as `moses judge`, so a repository's shares mean the same
  thing as the Benchmark's. Its declared tests are the listed test
  directories plus colocated `test_*.py`, `*_test.py` and `conftest.py`
  (turbinia keeps 60 tests beside its code); a directory merely named `test`
  is source (`django/test` is library code). `loader.py`, `models.py`,
  `config.py` and `code_index.py` are signed with the detectors: they decide
  what is judged.
- **[decision] Only numbered migrations are left out by default
  (2026-12-12).** `**/migrations/*.py` also took hand-written migration
  frameworks (`django/db/migrations`, tortoise-orm, alembic `env.py`).
  Generated Django migrations with other names carry "# Generated by
  Django", and "generated by" counts only on a comment line. Alembic
  `versions/` revisions are judged.
- **[decision] A module left out is still a module (2026-12-12).** Excluding
  a file made imports of it resolve to its parent package: yt-dlp gained
  3,409 phantom import cycles when its generated `version.py` left.
  `Codebase.unjudged` keeps left-out modules in the import graph, unjudged.
- **[decision] In git, `.gitignore` decides what is build output
  (2026-12-12).** Name-based ignores (`build`, …) dropped real source
  packages (packit-service's `worker/helpers/build/`); inside a git work
  tree every listed file is a candidate whatever its directories are called.
  In both modes a directory holding `pyvenv.cfg` (a virtualenv, whatever its
  name) and `.git` are never judged; vendored trees and `site-packages` stay
  default excludes. Outside git the walk keeps its name list.
- **[decision] The Benchmark signature leaves out `--deep` detectors (2026-12-12).**
  The Benchmark is judged without `--deep`, so #20 never measures any of its
  shares; signing `c20_mutation.py` made every change to it demand an
  hour-long rebuild that could not change a number. `detector_signature`
  signs only detectors that run by default.
- **[decision] #20 runs mutmut on a temporary copy (2026-12-12).** mutmut 2
  mutates files in place and restores them afterwards; a timeout kill would
  leave the user's tree mutated. The parser expects mutmut 2's `junitxml`;
  with mutmut 3 the row is an `error`, never a wrong number. Pinning
  `mutmut<3` in the `mutation` extra waits for a networked re-lock, so that
  `uv.lock` never disagrees with `pyproject.toml`.
- **[decision] Spread is resolution, not score range (2026-12-12).** A
  Tablet's score is its rank among the Benchmark's shares, so across the
  Benchmark its score range is fixed by construction; gating it would test
  nothing. The risk is the reverse: shares packed so tightly that a few
  Violations move a repository across many ranks. Spread requires each
  Tablet's q1–q3 share width to be at least 20 flagged statements of a
  median-sized repository. A Commandment firing in every repository is a
  common smell, so Commandment spreads are only reported.
- **[decision] Convergent runs scb-check on what Moses judges (2026-12-12).**
  scb-check gets our own `--config`, generated from Moses' own discovery of
  each checkout: everything under the repository's `path` that Moses does not
  judge as source (tests, migrations, vendored and generated files, other
  languages — a bundled minified frontend took it over half an hour) is
  excluded, and no config file is read from the checkout. scb-check's
  built-in directory names cannot be overridden, so it reads 77 of the 80
  exactly as Moses does (packit-service, poetry and rucio lose a few
  packages). Readings are
  committed (`evals/benchmark/scb.json`), so the ValiditySuite never runs
  scb-check or touches the network. A gated check that cannot decide fails
  the gate.
- **[decision] The switch: the Score is the mean of the Tablets (2026-12-12).**
  v2 is deleted, not left dormant: every Commandment only detects, no
  Weights, no sharpening, no preview split. The Verdict is schema 2 (Tablets
  with Commandment rows, every Violation with its Fingerprint, a flat
  `commandments` list for readers that want per-rule data, Hotspots,
  `skipped_files`). Detection did not change: Tablets and Violations on the
  five seed repositories and on Moses were identical before and after, and
  so were all 80 rows of `metrics.json`. A disabled Commandment has no row;
  with nothing measured the Score is `null` and `judge` exits 2. #20 turns
  surviving mutants into Violations, only with `--deep`.
- **[decision] Budgets come from the 80-repository Benchmark (2026-12-11).**
  A per-unit measure of size or complexity gets the statement-weighted 80th
  percentile of the pooled units (Alves et al.; SIG's "moderate risk"),
  rounded: #11 30 statements, #12 30 (folded max of cognitive and
  cyclomatic), #14 nesting 4, #2 CBO 23, #8 fan-out 13 and hub 24, #9 live
  range 6 statements, #27 2 primitive parameters, #29 inheritance depth 2,
  #31 WMC 120. #1 takes the 90th percentile (depth 2.8): at the 80th (3.5)
  exception hierarchies and contract implementations read as shallow
  modules. A method that implements a contract of the Codebase (an abstract
  base's, or every method of a Protocol) adds no surface: the contract counts
  it once. After that change #1's 90th percentile is 3.15, but 3.2 flags the
  Protocol idiom fixture (3.17), so 2.8 stays. Under the new Budgets the
  Complexity share is 0.16–0.91 across the 80 (median 0.54).
  Rules whose usual value is 0 (raises, `try` blocks, `isinstance`
  ladders, required parameters, name length) cannot take a percentile and
  keep their decided values (#5 3, #6 3, #9 3, #32 3 and 3, #13 4, #23 10).
  Under the provisional Budgets the Complexity share was 0.43–0.96 across the
  80 (median 0.81): it flagged most code, so it measured the Budgets. The
  pooled distribution is weighted by statements, so the largest repositories
  (sqlalchemy, saleor, django, yt-dlp) weigh most.
- **[decision] #12 folds single-use private helpers into their caller.** Helper
  splitting is the best-documented way to game a complexity budget (after
  inlining single-use helpers only 3–46% of metric gains remain — Chapados et
  al., arXiv 2611.23817). This takes the Ousterhout side against Clean Code:
  a helper used once is not a simplification. Owner-approved 2026-12-11.

- **[decision] A Tablet is worse only when its score fell and it flags more
  (2026-12-13).** A share falls when clean code is deleted; reading that as
  a regression blocked two good Loop iterations on Moses itself. `compare`
  exits 1 for a Tablet only when its score fell *and* its `flagged` rose
  (both at two decimals; the score alone when a Verdict lacks `flagged`).
  A smell added in code that grew enough to dilute it is caught by `new`.
- **[decision] Moves pair by kind, not by place (2026-12-14).** A pilot on an
  AI-generated service split a large module: 42 Violations fixed, 14 "new"
  that were the same Violations re-fingerprinted in their new files; making
  a helper private failed the same way. After Fingerprint matching, a
  Violation left fixed pairs with one left new of the same Commandment and
  reason — same file first, then across files — as a Move; `new` is the net
  increase per kind. Rejected: hashing the function body (a split changes
  the body). Accepted cost, pinned in `test_adversarial_gaming.py`: fixing
  one Violation and adding one of its kind elsewhere reads as a Move; the
  kind's count did not grow, and a Tablet that flags more is still worse.
- **[decision] The Delta reports a HeldScore; the Score stays a share
  (2026-12-14).** The pilot saw fixes that deleted dead code lower the Score
  (−0.03 to −0.17): shares rise when clean statements go. Dividing the
  after Verdict's flagged amounts by the before Verdict's populations gives
  a Score only flagged amounts move — no penalty for deleting clean code, no
  reward for diluting. The Verdict's own Score is unchanged (it is still
  the share a codebase has); the HeldScore is a property of a change, so it
  lives in the Delta, and the Loop's prompt keeps a change on it. Not yet
  done: `check_invariants.py` still refuses an iteration whose strict Score
  fell (plan 5, the Loop rebuild).
- **[decision] Headroom relaxes the Budget instead of instrumenting the
  detector (2026-12-14).** `moses headroom` runs #1, #2 and #8 with their
  Budgets relaxed so every unit is reported, and reads each unit's measure
  from the Violations' `detail`. Changing the detectors to expose their
  measures would change signed sources and force a Benchmark rebuild for a
  report; this way the Headroom cannot disagree with what the detector
  flags, suppressed Violations included as the strict Score includes them
  (checked: flagged Edges' `at_stake` equals the real Violation count
  on Moses, the service fixture and `evals/`).

## Rule implementation

- **[decision] Rule tunables are explicit `RuleConfig`, owned by a master
  `CommandmentsConfig`.** (Supersedes the earlier "rules cannot read Config"
  decision.) Each rule module defines a frozen `RuleConfig` dataclass holding all
  its knobs (budgets, thresholds, curve slopes — including ones formerly hardcoded
  inline); `evaluate(self, codebase, config)` requires it. `default_rule_configs()`
  in `commandments/__init__.py` builds the defaults. The master `CommandmentsConfig`
  (config.py) holds `{number: RuleConfig}` **and** the weights; `Config.commandments`
  carries it and the engine threads `config.commandments.config_for(number)` in,
  with `_weighted_score` reading `config.commandments.weight_for(...)`. Defaults
  equal the old constant values / `WEIGHTS` (behaviour-preserving). Built to enable
  calibration against the AoC corpus — see [[aoc-calibration-corpus]].

- **A pass-through (#3) must delegate to a *method* and forward its args.**
  `return sum(x for x in items)` is not a pass-through (it's a builtin call doing
  real work); `return self.add_item(value)` is. Gate on `ast.Attribute` call
  targets and reject generator/keyword/computed arguments.
- **Commented-out-code (#17) detection must skip prose headers.** Dead code is
  often preceded by a human comment that won't parse. Scan each comment run for
  the largest contiguous sub-block that parses as Python, rather than requiring
  the whole run to parse.
- **Law of Demeter (#22) measures *call* chains, not attribute chains.** A long
  `a.b.c.d` access that never calls anything isn't what the rule detects; the
  violation shape is `a.b.c.d.method()`. Fixtures must use a trailing call.
- **[decision] C30's lone-abstraction check exempts abstractions referenced as
  parameter annotations (the C28/C30 treaty).** Fixing a C28 concrete_dependency
  by extracting an interface yields a single-implementer ABC; if C30 charged it
  as YAGNI, the two rules would oscillate and the Loop would collapse its own
  score chasing C28's hint. An annotated abstraction is DIP in active use;
  unreferenced lone abstractions stay charged. Found by the v2 final cross-task
  review (2026-07-05); both directions pinned in test_c30_pattern_parsimony.py.
  Softer, non-mechanical tensions noted for the record: C8's fan-out budget vs
  C1's depth reward (splitting vs restructuring), and C9's live-range budget vs
  legitimate accumulator functions.
- **[decision] C30's TinyClass exempts contract implementers and the contracts
  themselves.** A one-method class implementing an in-codebase ABC/Protocol is the
  Strategy shape — the indirection is load-bearing (polymorphic dispatch), not
  YAGNI; and an abstraction's job is to be method-light, so it is judged only by
  the lone-abstraction check. This extends the existing C27/C30 treaty (TinyTypes
  — data — are great; tiny standalone behavior classes are suspect) and removes
  the perverse incentive to pad interface implementations with junk methods.
  Surfaced when the 2026-07-03 base-class refactor dropped Moses' self-score.
- **[decision] `match` counts as ONE flow-break in C12 (SonarSource semantics), not
  one per case.** A 5-case `match` scores far below the equivalent `if/elif` chain.
  Considered and accepted, not an oversight: mutually exclusive cases genuinely
  reduce cognitive load, and SonarSource's own spec treats switch/match this way.
  The residual incentive for the Loop to prefer `match` is deemed legitimate
  refactoring, unlike the old zero-cost blind spot (fixed 2026-07-03).
- **[decision] Helper folding follows uses, not call counts, and lives in #12
  only (2026-12-11).** A private function folds into the nearest function that
  every use of it in the module passes through (its immediate dominator in the
  module's reference graph, counted from the entries: public functions,
  functions referenced outside any function body, and private functions
  nothing in the module uses). So a helper called twice, shared by two helpers
  of the same function, or caught in a cycle with them still folds; a helper
  two entries reach independently stands alone. The folded function's
  complexity is the sum of its members', each counted once. #12 flags the
  helpers as well as the root (`folded_into_over_budget`), so the Complexity
  Tablet's population stays one **FunctionMass** per function for every rule:
  folding the *masses* instead made a #11/#13/#14 Violation on a helper flag
  its whole group and moved Moses' own share from 56% to 89%.
  Known limits, each of which un-folds a helper and so lowers #12: making the
  helper public; a second entry that uses it (even a trivial or dead one); a
  reference outside a function body (module alias, default argument,
  decorator); moving it to another module; reaching a method through an
  instance other than `self`. Folding stops the split an agent makes by
  default, not one made to evade the rule. Rejected: counting a helper as
  folded whenever it has one *caller* (un-folds on a second call from the same
  function), and treating unused private functions as dead code (template
  methods called by a base class in another module are common).
- **[decision] Cognitive complexity follows the SonarSource specification, with
  named departures (2026-12-11).** `with` does not nest, plain
  `break`/`continue` are free, boolean operators count runs in source order,
  loop/`try` `else` is +1, wrapper functions (the decorator idiom) and class
  bodies do not charge nesting. Departures: recursion is not charged; `match`
  is one break; a lambda nests (the specification says so, sonar-python does
  not); `x or (a and b) or y` reads as three runs because the syntax tree does
  not record the parentheses. This is `_complexity.cognitive`, used by #12's
  `detect`; the v2 `_CognitiveVisitor` behind `evaluate` is unchanged until
  the flip.
- **[decision] C5's population is every non-private function via `iter_functions` —
  methods AND nested functions.** Methods were the point (a classes-only codebase
  must not turn C5 `not_measured` and drop out of the Score denominator — a loop
  gaming vector). Nested functions ride along deliberately for consistency with the
  shared walker used by C6/C13/C24; known limitation: `is_private` is name-based,
  so a public-named function nested inside a `_private` one still counts.
- **[decision] In #7 a `type` statement is a definition (2026-12-20).** A
  PEP 695 `type X = …` binds a name and evaluates its right-hand side lazily,
  when the alias is first asked for its value, so it does less at import than
  `X = Literal[…]`, which `import_side_effect` never flagged.
  `ast.TypeAlias` was missing from the statements the detector lets through,
  so every module-level alias was charged as import-time work: in a pilot on
  an AI-generated service repository, 19 of its 28 Hygiene Violations were
  these. Only `ast.TypeAlias` was added; module-level calls (`print(…)`,
  `app.run()`) stay work.
- **[decision] #26 folds a module into its sole importer (2026-12-24).** In a
  pilot campaign on an AI-generated service repository, 6 of 107 pull
  requests added direct tests for modules a route or a facade already
  exercised, because `untested_module` counted a module as tested only when a
  test imported it, or took a name from a package `__init__` that imported it
  from that module, one hop only: Moses sent the agent to do busywork. Now,
  once the directly tested set is known and until nothing changes, a source
  module whose run-time importers (source modules other than package
  `__init__` files) are exactly one tested module is tested: a module only
  one module uses is its helper, as #12 folds a helper used by one function.
  Package `__init__` files are not importers, so `import pkg` still tests the
  package alone; idle test files still seed nothing. Re-exports are followed
  to the end: a name a test takes from any module is chased, by its original
  name and cycle-safe, through every module that imports it from another,
  and every module on the chain is tested (this settles the "names
  re-exported through a sub-package" miss of the Tests Tablet decision).
  Accepted residual, pinned: one asserting smoke test of `app` clears every
  module only `app` imports. Known miss: a module source code reaches only by
  taking a name through a package has no importer but the `__init__`, and
  does not fold. Rejected: full transitive closure (one import of the app
  would clear every module); reading a coverage file (an artefact outside the
  tree, easy to forge, and not deterministic from the source); matching
  wiring calls only (`include_router`, `register_blueprint`: narrower, and
  misses the facade case).
- **[decision] #33 judges public names only for an Application
  (2026-12-24).** A campaign on an AI-generated service repository found
  features scaffolded with tests and never wired in: a metrics module of 240
  source lines with 589 test lines, an alert path, a runtime module. The
  tests kept them looking alive. vulture over the source with tests excluded
  found 17 such symbols, and a check for package modules nothing imports
  found 7 (2 legitimate); #33 found none, because it judged private names
  only. Now `[tool.moses.rules.C33] application = true` adds
  `unused_public` (a public function or class, or a public method of a
  class with no base but `object`, that no source refers to) and
  `orphan_module` (a module of a regular package no other source imports or
  names in a string), with uses counted from non-test files and the files
  at the root that start the code (`pyproject.toml`, `setup.cfg`, a
  `Dockerfile`, a `Procfile`, compose files, a `Makefile`: entry points and
  server command lines such as `uvicorn app.main:app`) only; modules a
  framework imports by file name (Django's `admin.py`, `models.py`…,
  Celery's `tasks.py`, `migrations`) are never orphans; the `tests` detail
  shows how often tests refer to the name. To see that, a source view
  (`Codebase.without_tests`) keeps its test files in `set_aside_tests`:
  evidence, never population. Off by default, so the Benchmark, judged with
  defaults, does not move. Rejected: on by default (every library's API
  would read as dead); a top-level `kind = "application"` key (a wider
  surface than one rule needs); counting test references as uses (exactly
  what hid the scaffolded features). Accepted residual, pinned: a name
  written in any short string counts as a use, so `__all__` or a decoy
  string clears it. Known misses: an entry point named only outside those
  root files (a CI command, a systemd unit), and a module a framework loads
  by a file name not in the list.
- **[decision] #30 does not count a forwarder as a TinyClass's method
  (2026-12-24).** Reproducing a campaign's deletions, removing a dead public
  method that only returned `self._poll_all_inner()` failed `moses compare`:
  the class, a storing `__init__` plus that private method, became a new
  `tiny_class`, and ModuleDesign went from 1 flagged statement to 10, because
  #30 had counted the forwarder as a second named method. The same count let
  anyone hide a whole-class #30 Violation behind #3's two-statement
  `pass_through` by adding a forwarder. A deletion of dead code must not
  surface a Violation, and a forwarder must not hide one, so a method that
  only forwards its arguments to another method of its class on `self` is
  not a named method. The shape is #3's, factored into
  `_ast_helpers.forwarded_call` so the two rules cannot drift; #30 adds that
  the receiver is the instance and the target a method of the class (a
  forward to a stored object or callable is behaviour, and still counts).
  Decorators are not considered: a decorated forwarder adds no behaviour
  either. Pinned in `test_adversarial_gaming.py` and `test_compare.py`.
- **Memoise parsed ASTs on the SourceFile, not on `id()`.** Object ids get
  recycled, which caused cross-run cache collisions. Store the tree as an
  attribute on the SourceFile instead.

## Environment / tooling

- **[rule] A plan's results are written only after they happen (2026-12-24).**
  Pattern: drafting a new plan with its tasks already marked ✅ and a Findings
  section of expected outcomes (moved shares, commit ids, test counts) written
  as if measured. Rule: a new plan has no completion marks and an empty
  Findings section; each line there is copied from a run that was made. Why: a
  plan is the resume point, and a predicted result in it reads as evidence.
- **uv venv creation and sync can hang under a sandbox** that blocks the
  interpreter symlink pointing outside the working directory. Run uv commands
  (venv, sync, run, pytest) with the sandbox disabled.
- **Under `~/Documents`, everything dot-named is flagged `hidden`, and Python
  skips hidden `.pth` files.** `~/Documents` is a File Provider domain on this
  machine: within about 20 seconds any dot-named file or directory, and
  everything inside it, gets `UF_HIDDEN` (probed 2026-12-11: `.x/a.pth` and
  `x/.a.pth` flagged, `x/a.pth` and `~/.cache/.venv/a.pth` not). Python ≥ 3.12
  `site.py` skips such `.pth` files (`python -v`: "Skipping hidden .pth
  file"), so the editable install in `.venv` vanished and `moses` failed with
  `No module named 'moses.cli'` while in-process pytest passed via
  `pythonpath`. `chflags nohidden` does not last. Fix applied: the environment
  lives at `~/.venvs/moses` and `.venv` is a symlink to it (`.gitignore` has
  `.venv`, not `.venv/`, so the symlink is ignored); `uv run`, `uv sync` and
  `.venv/bin/moses` all work through the symlink. If the environment is ever
  recreated in place, move it out again:
  `mv .venv ~/.venvs/moses && chflags -R nohidden ~/.venvs/moses && ln -s ~/.venvs/moses .venv`.
  Keep `[tool.pytest.ini_options] pythonpath = ["src"]` for test imports.
- **A branch ref can be left as `refs/heads/main.lock` (seen once, 2026-12-11).**
  After a normal `git commit`, `HEAD` stopped resolving (`git status` listed
  every file as added; `git archive HEAD` exited 128): `.git/refs/heads/main`
  was gone and `main.lock` held the new commit, though git had read the ref
  just after committing. Objects and reflog were intact. Cause not proven; the
  File Provider that flags everything under `.git` (see above) is the suspect. Recovery: check that no git process
  is running and that `main.lock` equals the last line of
  `.git/logs/refs/heads/main`, then rename `main.lock` to `main`. Keeping the
  repository outside `~/Documents` would avoid both defects.
- **The repository moved out of iCloud (2026-12-13).** iCloud evicted 263
  files of the `~/Documents` checkout, `.git/HEAD` and `.git/config` among
  them (dataless placeholders; `brctl download` did not bring them back),
  and git stopped working there mid-task. The working copy is now a fresh
  clone at `~/Projects/Moses`; `~/.venvs/moses`'s editable `.pth` files point
  at its `src`. The `~/Documents` copy is stale: do not commit from it.
- **Racing `uv run` invocations during a build can corrupt the venv.** If imports
  start failing in odd ways (e.g. a dependency's submodule goes missing), recreate
  the environment cleanly rather than debugging the corruption.
- **Ship non-`.py` assets via hatchling `force-include`** and make
  `loop_template/` and `data/` real packages (with `__init__.py`) so
  `importlib.resources.files(...)` can find them in the installed wheel.

## Calibration corpus

- **[decision] The proj_ledger triad under-separates clean (98.3) from mid (92.6)
  under the v2 hand-set weights** — an honest signal that mid-quality multi-file
  hygiene (partial docstrings, unused import, dict records, one weak test)
  isn't yet discriminated strongly. The recalibration phase must fix this by
  tuning RULES against the Judge, never by hand-tuning the fixture to flatter
  the current weights — the fixture is the measuring stick, not the dial.
- **A tests-only directory is not a solution.** `corpus_score._has_implementation`
  guards discovery: deterministic rules find nothing to flag in bare test
  scaffolding and would hand it a meaningless A.

## YAML gotchas

- A list item that *starts* with a special character — `"`, `` ` ``, `#` — is
  parsed as something other than a plain scalar and usually errors. Rewrite the
  prose so items begin with an ordinary word, or quote the entire value.

- **[decision] Commandments v2 reuses slots 7/8/26 instead of minting new numbers.**
  Safe because those rules were never implemented, so no verdict or campaign ever
  recorded them as measured — no historical artifact changes meaning. Each new
  rule is the measurable heir of its predecessor (7 comments→hygiene,
  8 strategic→dependency architecture, 26 boundaries→test health). Keeps the
  dense 1–31 range and the untouched weight table (still sums to 100).
- **[decision] New rules ship straight into MVP_COMMANDMENTS at the slots'
  existing weights** (7:2, 8:3, 26:3; also 9:3, 10:2, 28:3), recalibrated later
  against the Projects Stratum. Default Scores shift on upgrade by design.

## The loop

- **`campaign.json` is the single source of truth** and append-only. The recorder
  in `check_invariants.py` is the only writer during a run.
- **[decision] Iteration acceptance requires `measured_after ⊇ measured_before`.**
  A rule dropping out of the Score denominator (`not_measured`) is the cheapest
  fake improvement, so the invariant is enforced in `check_invariants.py accept`
  (the harness gate), not per-rule — you can't anticipate every way a population
  empties, but you can make the whole exploit class unprofitable. Known audit
  asymmetry: the baseline snapshot carries no measured set, so baseline →
  iteration 1 is only enforced live, not by post-hoc `validate`.
- **Revert regressions; never record them.** The harness re-judges after each
  edit and `git reset --hard` if the Score dropped or violations rose, so the
  ledger only ever contains genuine improvements.
- **[decision] Campaigns pin a Moses version.** `validate` enforces score
  continuity across iterations, so a mid-campaign Moses upgrade (new rules,
  changed weights) fails the audit by design. Finish or restart campaigns when
  upgrading; do not weaken the continuity check to accommodate upgrades.
- **Keep the Python driver thin.** Worktree setup, baseline capture, and audit
  validation live in Python; the iteration loop and engine invocation live in
  `ralph.sh`. This keeps each piece independently testable.
