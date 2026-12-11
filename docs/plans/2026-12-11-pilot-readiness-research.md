# Pilot Readiness — Research (2026-12-11)

Research input for the next design iteration: review of the rule set, the evals,
and the adoption surface, plus a survey of outside work on encoding code
"taste" for agents. Goal of the iteration: make Moses credible enough to try on
company repositories.

**How to read the evidence.** "Ran" means executed in this session. "Read"
means a research agent read the code or the primary source and reported it;
spot-checked claims are marked. Outside sources were read by agents, not by the
author of this document; unconfirmed items are listed at the end of each
section.

## 1. Headline findings

1. **On real repositories the Score is mostly constant padding.** Judging
   requests, httpx and flask (ran), 12 of 28 scored **Commandments** sit at
   ~100 on every repo — including #12, the heaviest (Weight 16, ~18% of the
   Score) — and #16 sits at 0 on nearly all of them. The Score lands in a
   74–82 band for all three libraries and for Moses itself (80.7).
   Discrimination comes from about ten rules, most of which the rule audit
   flags as fragile (#7, #18, #21, #25, #30).
2. **The evals do not yet support the calibration claim.** Calibration moved
   held-out agreement by nothing (per-question Spearman 0.816 before and
   after). Five rules are never measured on the **Corpus**, six more are
   constant on it, and the **Judge** is a single unrecorded-model, single-shot
   score that could see filenames such as `synth_primitive.py`.
3. **The Loop is not safe to point at a work repo yet.** It never runs the
   project's tests, does not protect its own state directory from its own
   `git clean -fd`, and has no clean-tree check for `--in-place`.
4. **Outside evidence says: validate against something other than the number
   the agent optimises, and ship the score as a ratchet, not an absolute
   gate.** The closest academic prior art (SlopCodeBench) and the practitioner
   voice the owner asked about (Dex Horthy) both say deterministic
   maintainability metrics are easy to reward-hack and not yet tied to
   outcomes.
5. **Nobody else combines deterministic design-level rules (Ousterhout / GoF)
   with a keep-only-if-better loop.** Competing tools are either
   hygiene-level and deterministic (aislop, pyscn) or reach design level only
   through an LLM judge (desloppify). That niche is Moses' to keep.

## 2. Current state (ran)

| Check | Result |
|---|---|
| Test suite | 316 passed, 1 skipped — but only with the venv's `bin/` on `PATH` and `PYTHONPATH=src` (see 2.1) |
| `moses judge src/moses` | 80.66, Grade A; 52 files, 5,960 non-blank LOC; 4.6 s |
| requests (repo root / `src/requests`) | 77.5 B / 73.6 B; 9.4 s / 3.9 s |
| httpx (repo root / `httpx`) | 81.8 A / 76.9 B; 10.1 s / 5.8 s |
| flask (repo root / `src/flask`) | 78.2 B / 75.5 B; 9.4 s / 5.3 s |
| fastapi, django | see 2.3 |

No rule raised on any repo. #4, #19, #20 are never measured by default; #28
was `not_measured` on all three libraries (it needs an in-codebase ABC or
Protocol).

### 2.1 Environment defect found on the way

The installed `moses` console script fails with `No module named 'moses.cli'`.
Root cause (ran): every file under `.venv` carries the macOS `hidden` flag, and
Python 3.12.6's `site.py` skips hidden `.pth` files (`python -v` prints
"Skipping hidden .pth file"), so the editable install is invisible. Clearing
the flag fixes the import, and something re-applies it within about three
seconds; `~/Documents` is a File Provider domain, which is the likely source
(not proven). The existing lesson blaming a missing trailing newline in the
`.pth` is probably this same defect misdiagnosed.

Two real bugs surfaced behind it (read, spot-checked):

- `loop_runner.py:235` falls back to `sys.executable` when `moses` is not on
  `PATH`; `ralph.sh:102` then runs `python judge …`, which cannot work.
- `ralph.sh` calls whatever `python3` is first on `PATH` for
  `check_invariants.py`, not the interpreter Moses runs under.

### 2.2 Per-rule scores on real repositories (ran)

ScoreContribution per rule; `--` is `not_measured`.

| Rule | flask | flask pkg | httpx | httpx pkg | requests | requests pkg | Moses |
|---|---|---|---|---|---|---|---|
| 1 Deep modules | 57 | 94 | 97 | 100 | 100 | 100 | 100 |
| 2 Loose coupling | 100 | 100 | 100 | 100 | 100 | 100 | 100 |
| 3 Pass-through | 83 | 77 | 87 | 73 | 86 | 63 | 86 |
| 5 Pull complexity down | 100 | 100 | 100 | 100 | 100 | 100 | 95 |
| 6 Errors out | 94 | 90 | 96 | 90 | 95 | 89 | 99 |
| 7 Hygiene | 55 | 65 | 69 | 69 | 9 | 11 | 32 |
| 8 Dependency architecture | 60 | 0 | 58 | 22 | 55 | 29 | 100 |
| 9 Names | 100 | 100 | 100 | 100 | 88 | 88 | 77 |
| 10 One name per concept | 60 | 60 | 50 | 50 | 50 | 50 | 100 |
| 11 Small functions | 100 | 100 | 100 | 100 | 100 | 99 | 100 |
| 12 Cognitive complexity | 100 | 100 | 100 | 100 | 100 | 100 | 98 |
| 13 Few parameters | 100 | 100 | 100 | 100 | 100 | 100 | 100 |
| 14 Nesting | 100 | 75 | 100 | 56 | 88 | 75 | 50 |
| 15 CQS | 46 | 58 | 74 | 47 | 73 | 57 | 42 |
| 16 DRY | 0 | 0 | 0 | 0 | 0 | 32 | 0 |
| 17 Commented-out code | 100 | 100 | 99 | 97 | 100 | 100 | 100 |
| 18 Empty catch | 36 | 61 | 79 | 60 | 9 | 0 | 0 |
| 21 Cohesion | 41 | 2 | 65 | 61 | 0 | 47 | 89 |
| 22 Demeter | 100 | 100 | 100 | 100 | 100 | 100 | 100 |
| 23 Narrow scope | 88 | 100 | 90 | 100 | 90 | 100 | 92 |
| 24 Immutability | 70 | 54 | 80 | 69 | 77 | 52 | 84 |
| 25 Magic numbers | 94 | 94 | 41 | 41 | 53 | 51 | 0 |
| 26 Test health | 100 | 0 | 100 | 0 | 100 | 0 | 0 |
| 27 Data over primitives | 69 | 70 | 86 | 86 | 75 | 75 | 50 |
| 28 Interfaces | -- | -- | -- | -- | -- | -- | 100 |
| 29 Composition | 100 | 100 | 100 | 100 | 100 | 100 | 100 |
| 30 Pattern parsimony | 2 | 39 | 22 | 40 | 30 | 18 | 100 |
| 31 Class complexity | 100 | 100 | 100 | 100 | 91 | 82 | 100 |

Reading it:

- **Saturated high:** #2, #5, #11, #12, #13, #22, #29, #31, and nearly #1, #6,
  #17, #23. These are mean- or p95-based metrics with generous budgets; the
  mean dilutes over many trivial functions.
- **Saturated low:** #16. A slope of 1000 means 10% duplicated tokens scores 0,
  and identifiers, strings and numbers are all normalised away.
- **Scope artefacts:** #26 is 100 or 0 depending only on whether the judged
  path includes `tests/`; #8 swings with the judged root.
- **Suspect verdicts:** flask scores 2 on #30 (Weight 7) judged from the repo
  root, and requests scores 0–11 on #7 and #18.

### 2.3 Large repositories (ran)

| Target | Files | Non-blank LOC | Time | Score | Lowest rules |
|---|---|---|---|---|---|
| fastapi package | 54 | 21,254 | 12 s | 72.4 B | #11, #16, #26, #30 at 0 |
| fastapi repo root | 1,239 | 117,607 | 61 s | 80.0 A | #7, #16, #30 at 0 |
| django package | 909 | 144,105 | 95 s | 70.9 B | #10, #16, #18, #28 at 0 |

- **Throughput is about 1.5–2 kLOC per second**, single process: usable for an
  audit, too slow for a per-edit hook on a large repo.
- **Judging more files raises the Score.** fastapi's repo root adds ~1,100
  documentation example files and scores 7.6 points higher than the package
  alone. Mean-based metrics reward dilution.
- `ast.parse` warnings from the judged code (`SyntaxWarning: invalid escape
  sequence`) leak to stderr.

## 3. Rule set audit (read)

Score assembly: `Σ w·sharpen(S, γ) / Σ w` over enabled, measured rules, with
`sharpen = 100·(S/100)^γ` and γ = 0.75, which lifts every sub-100 score. The
effective default denominator is 90, not 100 (#4, #19, #20 absent).

### 3.1 Overlap clusters

| Cluster | Members (Weight) | What overlaps |
|---|---|---|
| Function complexity | #11 (3), #12 (16), #14 (1), #31 (2) | #12's cognitive visitor already charges nesting (#14); its cyclomatic half is the same radon figure #31 sums. A long, branchy, deep function is charged four times. |
| Interface width | #1 (2), #5 (5), #13 (3) | All three count parameters. #5 and #13 are near-collinear. |
| Coupling | #2 (4), #8 (3), #22 (3), #28 (3) | Partial: #2 counts any imported name used by a class, #8 in-codebase module edges. #22 is independent and almost never fires. |
| Indirection | #3 (2), #4 (3, held out), #30 (7) | A forwarding method is a #3 hit and, with #4 enabled, a #4 hit. |
| Class shape | #21 (2), #31 (2), #30 (7) | Splitting a class improves #21 and #31 and triggers #30 — a three-way oscillation. |
| Naming / scope | #9 (3), #23 (2) | #9 contains a copy of #23's live-range walk; a long-lived single-char name is charged by both. |

Nested functions are counted twice (own entry and inside the parent) in #6,
#12, #14, #15, #23 and #24. #23 works against #11: it divides by function LOC,
so splitting a function raises the #23 penalty.

### 3.2 Fragile rules, worst first

| Rule | Problem |
|---|---|
| #30 (7) | Walks nested classes, so Django `class Meta:` and pydantic `class Config:` are tiny classes; also constant holders, one-test test classes, one-method views, mixins. Matches classes by bare name across files. |
| #12 (16) | Mean over all functions, diluted by getters and tests. Not SonarSource semantics: `elif` is charged as nested, `else` is free, ternaries and `try` are uncounted. Gameable by extracting helpers: the mean drops, total complexity does not. |
| #16 (5) | Normalises all identifiers and literals, so import lists, enum members, pydantic fields, parametrize tables and migrations read as duplication. Scores test files. Docstring promises jscpd; nothing calls it. |
| #25 (3) | Every numeric literal counts, so `TIMEOUT = 30` — the recommended fix — still counts. Flags `range(10)`, HTTP codes, `max_length=255`. |
| #18 (2) | One empty handler per 1,000 LOC scores 0, yet it misses `except Exception: return None`, log-and-swallow, and `contextlib.suppress`. |
| #7 (2) | `import_side_effect` flags any top-level call: `app.include_router(...)`, `logging.basicConfig()`. `unused_import` ignores `__all__`. |
| #21 (2) | Scores test classes (N independent tests gives LCOM4 = N). |
| #6 (3) | Charges guard clauses and validators for raising. |
| #24 (4) | Exclusive branches count as reassignment; annotated assignment, loop targets and walrus are invisible. |
| #27 (1) | Unannotated parameters are skipped, so deleting annotations raises the Score. |
| #8 (3) | Module names derive from the judged root: judging a repo root with a `src/` layout likely leaves absolute imports unresolved. Counts `TYPE_CHECKING` and function-local imports as edges. |
| #26 (3) | Counts lines, not behaviour; sees only tests under the judged path. |

### 3.3 Not covered by any rule

Dead code beyond unused imports; redundant or narrating comments; TODO debris;
print and logging debris; broad `except Exception` with a non-empty body;
needless `None` checks and defensive `try`; file and class length; annotation
coverage as a score; boolean flag parameters; `# noqa` and `# type: ignore`
debris; test quality beyond ratio and assertion count (skips, tautological
asserts, mock density).

### 3.4 Docs that disagree with code

- `docs/commandments.md` and `config.py` say the Weights and γ were calibrated;
  `docs/spec.md` and `docs/lessons.md` say hand-set. The optimiser has not been
  run since Commandments v2; `calibrated_weights.json` is a stale snapshot.
- `docs/spec.md` and `README.md` give the Score formula without γ.
- README says 306 tests; 317 are collected.
- "31 briefs served by `moses prompt`": the YAML lacks 4, 19, 27 and 30 — and
  #30 is in the scoring set at Weight 7.
- `jscpd_path` and `mutmut_path` are accepted in config and read by nothing.

## 4. Evals audit (read; numbers recomputed from `comparison.json`)

**Corpus.** 24 AoC questions, 126 single-file solutions of 14–266 non-blank
LOC (five or six per question: two LLM-written tiers, two mined, the owner's
own, sometimes a mid tier), plus one Projects question with three synthetic
solutions that have no Judge score. The history-of-Moses stratum exists only
as a generator. `splits.json` mixes years, contradicting the spec.

**Agreement with the Judge (n = 129).**

| Subset | n | Pearson | Spearman | Bias (Moses − Judge) | Moses SD | Judge SD |
|---|---|---|---|---|---|---|
| All | 129 | 0.63 | 0.62 | +11.8 | 12.8 | 21.5 |
| Train | 66 | 0.56 | 0.55 | +11.4 | 12.3 | 19.3 |
| Validation | 27 | 0.72 | 0.67 | +11.8 | 10.7 | 21.7 |
| Test | 36 | 0.66 | 0.70 | +12.6 | 15.0 | 24.8 |

Moses is about 12 points more lenient and has roughly 60% of the Judge's
spread. It ranks clean above primitive correctly; it fails on mid-tier real
solutions (the mined ones and the owner's), where the Judge cites cryptic
names, copy-pasted halves, debug prints, and outright broken code.

**Calibration.** The optimiser tunes 31 Weights and γ on 13 questions by
coordinate ascent on mean within-question Spearman. Held-out result: 0.816
with default Weights, 0.816 with tuned Weights. It cannot fix the level bias
or the compression, because the objective is rank-only, and it never touches
RuleConfig knobs.

**Per-rule signal vs the Judge (pooled Spearman).** Carrying signal: #9
(0.50), #12 (0.46), #14 (0.38), #24 (0.36), #16 (0.34), #11 (0.29). Negative:
#1 (−0.36). Zero or constant: #2, #10, #18, #22, #26, #29, #30 (Weight 7),
#5 (Weight 5). Never measured: #4, #8, #19, #20, #28.

**Weaknesses.**

- One LLM judge, one sample, model and prompt unrecorded, filename visible.
- Part of the 0.62 is the tool recovering a spectrum an LLM was asked to
  write.
- AoC scripts exercise none of the architecture, testing or hygiene rules that
  matter on a service codebase.
- Rules were redesigned while looking at the full Corpus, test questions
  included.
- Nothing checks that a Loop's Score gain is a real quality gain.
- Grade thresholds and the CI exit code are calibrated against nothing.

## 5. Adoption surface audit (read)

| Area | State |
|---|---|
| Library API | None documented. `moses.engine.run(path, Config())` works; `__init__` exports only `__version__`. |
| Config | YAML via `--config` only; no discovery. Accepts `enabled`, `disabled`, `excludes`, `deep`. Unknown keys ignored silently. RuleConfig knobs, Weights and γ cannot be set from a file, although `CommandmentsConfig.from_dict` exists. |
| Excludes | `fnmatch` on paths relative to the judged path. Defaults omit `migrations`, `vendor`, generated code. No `.gitignore` support. |
| Robustness | Syntax-error files are counted in LOC and silently skipped by AST rules; non-UTF8 files are dropped silently. File symlinks are double-counted. |
| CI | Exit 0/1/2 by Grade; exit 2 collides with click usage errors. No `--fail-under`, no baseline or changed-files mode, no SARIF or annotations, no per-violation suppression, no per-path overrides. |
| Performance | Single-process, no cache. Synthetic 157k LOC took ~137 s (contended). Hot spots: repeated `ast.walk`, `_node_non_blank_loc` re-splitting the file per function, C16's `file_of` linear scan. |
| Packaging | 0.1.0, Python ≥ 3.12, hatchling with `force-include` for assets. No LICENSE. Personal email in package metadata. `pygount` extra is unused. |

**The Loop on someone else's repo (read, spot-checked against `ralph.sh`).**

1. **No test gate.** The harness accepts on Score and violation count alone;
   running the project's tests is only a request in the prompt.
2. **State directory unprotected.** `.moses/` is not excluded from git, so the
   reject path's `git clean -fd` deletes `campaign.json`, and the accept
   path's `git add -A` commits it. The integration test works around this by
   adding `.moses/` to the fixture's `.gitignore`.
3. **Engine self-commits look like "no changes".** `prompt.md` tells the agent
   to commit; `ralph.sh` step 3 only compares the working tree with `HEAD`, so
   a committed change skips re-judging and recording. Derived from the code;
   needs a failing test to confirm.
4. **`--in-place` has no clean-tree check** before `reset --hard` and
   `clean -fd`.
5. **The prompt is written about Moses' own internals** (`RuleConfig`,
   `WEIGHTS`, "corpus scores").
6. The engine runs with the user's full environment, `claude -p …
   --permission-mode acceptEdits`, no per-iteration timeout.

## 6. Outside work

### 6.1 Gabriel Orlanski — SlopCodeBench

Orlanski et al., "SlopCodeBench: Benchmarking How Coding Agents Degrade Over
Long-Horizon Iterative Tasks", arXiv 2603.24755 (v2 May 2026), NeurIPS 2026.
Code: `SprocketLab/slop-code-bench`; metric CLI `gabeorlanski/scb-check`
(PyPI `scb-check`).

- **Design.** 36 hand-written problems, 196 checkpoints. At each checkpoint
  the agent gets only the new spec and its own previous workspace. Python
  only.
- **Erosion.** `mass(f) = CC(f) · sqrt(SLOC(f))`; erosion is the share of
  total mass held by functions with CC > 10. A cognitive-complexity twin
  exists.
- **Verbosity.** The fraction of SLOC covered by the union of three line
  sets: ast-grep slop-rule hits, exact Type-2 clones (identifier- and
  literal-normalised subtree hashes), and trivial wrappers.
- **Rule pack.** 197 ast-grep YAML rules in eight files — conditionals,
  loops and comprehensions, dict patterns, defensive code, booleans, type
  conversions, annotations, misc. Samples: `except-return-static-sentinel`,
  `defensive-try-soup-function`, `isinstance-guard-raise`,
  `section-banner-comment`, `identity-wrapper-function`,
  `manual-find-return-none`. (The paper says 137; the count was not
  reconciled.)
- **Human baseline.** 473 Python repos: verbosity 0.19 ± 0.11, erosion
  0.34 ± 0.22. Agent checkpoints: 0.44 and 0.68. Erosion rises in 77% of
  agent trajectories; verbosity growth is almost all duplication.
- **Validity, by the authors' own account.** Erosion does not predict
  next-checkpoint correctness (−0.02) and plain LOC predicts cost better
  (0.50 vs 0.17). No human-judgement validation.
- **Interventions.** An anti-slop prompt lowers the level (verbosity −28 to
  −36%, erosion −34 to −58%) but not the slope, costs 2.4 pp of solve rate and
  12% more per checkpoint. A November 2026 blog post reports slop "moving":
  newer models trip fewer rules while producing new shapes.
- **Follow-up.** "Can Agents Design Libraries for Agents?" (arXiv 2609.36730)
  scores a library by downstream programs: pass fraction squared times a
  simplicity ratio against a reference.
- **Reuse.** MIT in `pyproject`, Apache-2.0 in `LICENSE` — unresolved. The
  rule YAMLs are plain ast-grep and portable.

### 6.2 Dex Horthy

Sources: `ace-fca.md` (Aug 2025), `wsff.md` "Why Software Factories Fail"
(Jul 2026), three SlopCodeBench benchmarking posts (Jul–Oct 2026), the No AI
Slop Manifesto (Nov 2026), the `humanlayer/skills` control-loop skill, the
`humanlayer/humanlayer` repo.

- **His workflow moved upstream.** Research-plan-implement was replaced:
  the 85-instruction planning prompt was skipped half the time, thousand-line
  plans gave no review leverage, and "you don't need to read the code" was
  reversed to "Read the dang code". Taste is now encoded *before* code as
  "program design": call-stack trees, file-tree diffs, types and signatures.
- **Why agents slop.** "Tests give you feedback in seconds, but the cost
  function of bad architecture is measured in weeks, months, maybe even
  years"; "there is no penalty for eroding codebase maintainability". He
  names Ousterhout, *Clean Code* and Fowler as the definition.
- **Deterministic checks are a floor.** "Anything a linter, type checker, or
  automated check can catch, we let it catch." His repo runs lint and
  typecheck in a Stop hook that exits 2, and blocks the agent from filtering
  check output.
- **Control-loop vocabulary.** Set point, sensor, controller, actuator, and a
  "dampener": a regression gate comparing the sensor against a baseline "so
  the problem can't get *worse*". Sensor qualities: repeatability, cost,
  "whether it can be silently disabled".
- **Against scores as gates.** "I'm not totally sold on 'linting the slop
  away' just yet"; "the link between any one of them and 'is this codebase
  easy to change and evolve' is not yet established"; "its easy for a model
  to reward hack any of them"; "splitting code into more helper functions can
  lower average complexity without making the code easier to change". A
  cleaner slop meter coincided with fewer strict passes in his runs.
- **The oracle he trusts.** Strict pass on an incrementally revealed spec, or
  handing the codebase to a weaker model and seeing whether it can do the
  next checkpoint.

### 6.3 Comparable tools

| Tool | Method | Worth copying |
|---|---|---|
| desloppify (4.2k stars) | 25% detectors, 75% LLM review; "strict" score counts suppressed issues | Suppressions count against the strict score. Users report it "totally rewriting the codebase" and 1.2M-token runs. |
| aislop | Deterministic, hygiene-level; per-rule penalty caps | Baseline quality gate, `--changes --base` diff gating, score withheld when nothing is measurable. |
| AI-SLOP-Detector | Deterministic, 39 Python AST rules | `snapshot` / `prove`: a fix is rejected if the finding vanished through a suppression, a deleted symbol, a config change or a changed test. |
| pyscn | Deterministic; 100 minus capped per-dimension penalties | Per-dimension caps. A user got an A on code they were "not too proud of". |
| skylos | Dead code and a "done gate" | Gate limits read from the base branch, out of the agent's reach. |
| CodeScene Code Health | Proprietary, 1–10 | The only score with (vendor-authored) outcome evidence. |
| import-linter, tach | Architecture contracts | Per-repo layer rules — taste that is specific to one codebase. |

Recurring LLM-smell detectors across these tools: swallowed failure
(`except` returning a success literal), constant stub, vestigial parameter,
thin wrapper, narration comments, hidden-fallback `.get(k, {}).get(...)`
chains, `isinstance` ladders, optional-parameter sprawl, function-local
imports, placeholder names, unfailable tests, newly added suppressions.

Delivery patterns: committed baseline that may only shrink; diff-only gating
on PRs with a whole-repo audit on a schedule; Stop hooks; lint messages
written as remediation instructions (OpenAI, "Harness engineering", Feb
2026); warn first, promote to error later (Factory); a retry cap before
handing back to a human (Stripe).

### 6.4 Evaluation literature

| Source | Finding |
|---|---|
| Borg et al., "Ghost Echoes Revealed" (arXiv 2408.10754) | On 304 expert-labelled files, `LoC ≤ 275` alone reaches AUC 0.95 — level with CodeScene Code Health and above the average human expert. A score must beat size. |
| Dillmann et al. (arXiv 2401.12714) | A maintainability predictor's sign reverses once LOC is controlled. |
| Patel et al., CodeThread (arXiv 2606.21804) | Agents resolve up to 13% fewer tasks on agent-written code; complexity deltas do not explain it — added LOC and error-contract drift do. |
| Chapados et al., "Metrics-in-the-Loop" (arXiv 2611.23817) | Feeding complexity back to agents cuts erosion without correctness gain; after inlining single-use helpers only 3–46% of the improvement remains. |
| Midolo et al. (arXiv 2601.13139) | LLM refactoring of Python classes improves smells and metrics while readability falls. |
| CoReEval (arXiv 2510.16579) | LLM-vs-human readability agreement: Pearson 0.02 on Python. |
| Ayyagari (arXiv 2609.33044) | Pinned, temperature-0 judges flip ~40% of close calls. |
| CodeJudgeBench (arXiv 2507.10535) | Pairwise beats pointwise judging, but order matters. |
| Alves, Ypma, Visser (ICSM 2010) | Derive thresholds from a pooled benchmark of repositories, not from opinion. |
| Dawes (1979) | Unit weights are robust when the sample is small relative to the parameters. |
| arXiv 2612.02421 | Agents cleared the warning but kept the bug in 22–75% of trap cases. |

No public dataset of human maintainability ratings for LLM-written Python was
found. The 473-repo human panel and the checkpoint trajectories of
SlopCodeBench are the best available known-groups material.

## 7. What this implies

1. **Change what the rules aggregate.** Means and p95s dilute on real
   codebases. Tail-mass metrics (share of complexity mass in over-budget
   functions) dilute far less: a trivial function adds almost no mass to the
   denominator. They are still a share, so a comparison between two Verdicts
   must also look at absolute flagged mass.
2. **Collapse the 28 scored rules into a handful of families** scored once
   each, so that one long branchy function is not charged four times and the
   Score is not 60% constant.
3. **Derive budgets from a benchmark of real repositories**, not from
   hand-set constants or from AoC scripts.
4. **Replace "calibrate Weights against one Judge" with a validity suite**:
   beat a LOC baseline; metamorphic invariants (formatting, renaming,
   inlining single-use helpers); known groups (human vs agent repos, early vs
   late checkpoints); a recorded multi-judge pairwise protocol on a small
   multi-file set.
5. **Add the slop the rules cannot see**: defensive fallbacks, swallowed
   failures, narration comments, clones, dead code, vestigial parameters.
6. **Deliver as a ratchet**: committed baseline, changed-files gating,
   suppressions that are counted rather than free, tests-must-pass in the
   Loop, gate configuration read from the base branch.
7. **Fix the Loop before anyone else runs it.**

## 8. Not done

- `scb-check` was not run against the trial repos: executing the downloaded
  tool was blocked in this session. Convergent validity against it remains to
  be measured.
- Claims marked "read" about `ralph.sh` self-commit handling and C8 on a
  `src/` layout are derived from the code, not reproduced.
- The mechanism re-hiding files under `.venv` was not identified.
