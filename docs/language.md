# Canonical Language

Moses uses a small, fixed vocabulary. These terms are PascalCase domain nouns;
use them consistently in code, docs, and reports.

| Term | Meaning |
|------|---------|
| **Commandment** | One of the 34 rules. Identified by a stable number 1–34. A Commandment detects Violations; it belongs to exactly one Tablet. Slots 7/8/26 were re-purposed in v2 (never implemented or measured before); 32–34 were minted in v3 because every earlier slot had been measured. |
| **Tablet** | A group of Commandments scored once: Complexity, Duplication, ErrorHandling, ModuleDesign, Clarity, Hygiene, Tests. The Score is the mean of measured Tablet scores. |
| **Violation** | One located breach of a Commandment: reason tag, file, Span, enclosing symbol, Fingerprint, suppressed flag. |
| **Span** | The lines a Violation covers: the evidence of the smell, not its container (a statement, a `def` or `class` statement, an over-budget function, a small incohesive class). With a column, a Span names the one statement beginning there. |
| **FlaggedShare** | A Tablet's (or Commandment's) Metric: the share of its population flagged by the union of unsuppressed Spans. The population is counted in statements, never in lines: a Span flags every statement it touches; a Span lying wholly in comments is charged one statement per comment line, and a comment that is not flagged weighs nothing. Complexity weights functions by their FunctionMass instead. |
| **FunctionMass** | One function's weight in the Complexity Tablet: `CC·√statements` of a top-level function or method, closures included and docstrings aside. It is flagged when its `def` line, or a closure's, lies inside a Violation's Span. |
| **FoldedFunction** | A function judged together with the private helpers used only on its behalf (#12): their cognitive and cyclomatic complexity count as its own. |
| **ClassIndex** | Every class of a Codebase keyed by module and qualified name, with the names and annotations each file uses resolved through its imports. ModuleDesign and Clarity rules match classes through it, so two classes of one name in two modules stay apart. Module names are taken from the source root (`src/` layout aware). |
| **CodeIndex** | One SourceFile's parse and structure, built once and shared by every Commandment: its syntax tree, every node in walk order, its functions and classes with qualified names, and each node's enclosing symbol. Detectors walk through it rather than re-walking the tree (`src/moses/code_index.py`); it is signed with the detectors. |
| **Clone** | A run of sibling statements inside a function whose shape occurs elsewhere in the Codebase (#16). Shape is the syntax tree without what a copy-and-adapt edit changes (names of variables and parameters, string and number literals, annotations, docstrings) and with what makes code do the same thing (structure, operators, attribute names, names of called functions). |
| **Fingerprint** | A Violation's identity across runs: a hash of Commandment, reason, relative path, enclosing symbol and ordinal. Survives line shifts; a rename or a move to another file changes it (compare then pairs the two as a Move). |
| **Suppression** | A `# moses: ignore[CNN]` comment on the first line of a Violation's Span or alone on the line above it (above the decorators of a decorated definition). The Violation leaves the Score but stays in the Verdict and in the strict Score. A bare `# moses: ignore` is an error; one that matches nothing is stale. |
| **Budget** | A per-unit threshold in a RuleConfig above which a unit is flagged (e.g. cognitive complexity per function). Proposed from the Benchmark, then fixed. |
| **Benchmark** | The pinned set of open-source repositories (`evals/benchmark/repos.toml`) whose FlaggedShare distribution defines Normalisation and proposes Budgets. Distinct from the Corpus. |
| **Delta** | The result of comparing two Verdicts: new, fixed, moved (Moves) and persisting Violations by Fingerprint, newly suppressed ones, Score, HeldScore and per-Tablet movement, and whether the two are comparable (and why not). |
| **Move** | A Violation that changed place, not kind, between two Verdicts: one left fixed after Fingerprint matching, paired with one left new of the same Commandment and reason (in its own file first, then across files). Neither new nor fixed. |
| **HeldScore** | The Score the "after" Verdict of a Delta gets when each Tablet's flagged amount is divided by the "before" Verdict's population: only flagged amounts move it, so deleting or adding clean code leaves it. |
| **Headroom** | For a unit judged against a cliff Budget (#1, #2, #8: crossing flips many Violations at once), the steps of its own measure to the Budget and the Violations that flip when it crosses. `moses headroom`. |
| **ImportGraph** | The directed graph of in-codebase module imports built by #8 (Dependency Architecture); cycles, excess fan-out, and god modules are its violation shapes. |
| **Score** | The overall quality measure in [0, 100]: the unweighted mean of measured Tablet scores. The *strict* Score counts suppressed Violations. |
| **Grade** | The letter A–F derived from the Score. |
| **Metric** | The raw measured quantity before Normalisation. Since v3 this is always a FlaggedShare. |
| **Normalisation** | The mapping from a FlaggedShare to a score in [0, 100]: its position among the Benchmark repositories, piecewise linear between quantiles. One mechanism for every Tablet and Commandment. |
| **Verdict** | The full result object: Score, Grade, per-Tablet and per-Commandment results, Violations, Hotspots, skipped files, overview, meta. |
| **Hotspot** | A file ranked by its contribution to Tablet FlaggedShares. |
| **Codebase** | The loaded source tree: a root plus a list of SourceFiles. A source view (`without_tests`) keeps its test files aside (`set_aside_tests`) as evidence, never as population. |
| **Application** | A Codebase whose public names have no callers outside it: a service or a tool, not a library. Set per rule with `[tool.moses.rules.C33] application = true`; #33 then judges public names and modules no source uses. |
| **SourceFile** | One Python file with its text and derived line counts. |
| **Loop** | An autonomous improvement campaign (the RALPH harness). |
| **Iteration** | One pass of the Loop: judge → improve → verify → commit → record. |
| **Campaign** | The whole Loop run, recorded in `campaign.json`. |
| **Concept** | A domain type — a class, `NewType`, `Enum`, dataclass/`NamedTuple`, or known value type (`datetime`, `Decimal`, `UUID`, `Path`) — as opposed to a raw primitive. #27 flags a signature with more than two parameters annotated with Primitives (a Budget from the Benchmark). |
| **Primitive** | A raw built-in scalar/container that carries no domain meaning: `str`/`int`/`float`/`bool`/`bytes`/`None`, `Any`, and unparameterized `dict`/`list`/`tuple`. |

## Evaluation and model vocabulary

| Term | Meaning |
|------|---------|
| **Corpus** | The solution set of known quality tiers under `evals/corpus/`, used by the ValiditySuite as known-groups data. Two Strata: AoC (single-file; 2024 trains, 2022/23 tests) and Projects (multi-file). |
| **Stratum** | A Corpus subset with its own solution convention: the AoC Stratum (one `.py` file = one solution) and the Projects Stratum (one subdirectory = one solution, scored as a unit). |
| **ValiditySuite** | The checks under `evals/validity/` that are Moses' evidence of measuring quality: spread, beats-size, metamorphic invariance, injection, idioms, convergence with `scb-check`. Replaces Calibration. |
| **Judge** | The LLM-as-judge: a holistic code-quality % (0–100) with justification, assigned independently of Moses. Historical secondary signal since v3; nothing is tuned against it. |
| **Comparison** | The single file (`evals/corpus/comparison.md`, backed by `comparison.json`) laying each solution's Moses Score beside its Judge score. |
| **RuleConfig** | A single Commandment's configuration — its Budgets and detection thresholds — as an explicit frozen dataclass passed into the rule. Defaults live with the rule; `[tool.moses.rules.CNN]` overrides them. |
| **LoneAbstraction** | A nominal abstraction (ABC / `@abstractmethod` class) with ≤1 in-codebase subclass — YAGNI indirection. A C30 over-engineering signal. |
| **TinyClass** | A class that is a function in disguise (C30, Score v3): an `__init__` that only stores its arguments, one other method that changes no state (a method that only forwards to another of its methods does not count), no other dunder, no base but `object`/`Generic`, nothing inheriting from it, and no parameter asking for it by annotation. |
| **TinyType** | A small domain data type — a Concept with little or no behavior (dataclass, NewType, Enum, NamedTuple, small value class). Exempt from #30's TinyClass signal: tiny *data* types are vocabulary, tiny *behavior* classes are indirection. |
| **DelegationWrapper** | A class that stores an injected object and forwards ≥3 public methods to it by the same name — a layer adding no abstraction. The C4 signal. |
| **CommandmentsConfig** | The master scoring config: every Commandment's RuleConfig; carried on `Config.commandments`. |
| **Dashboard** | The live Textual view of a running campaign (`moses loop watch`); a read-only renderer of `campaign.json` / `loop.log`. Distinct from the headless `moses loop run`. |
| **MeasuredSet** | The set of Commandment numbers with status `measured` in a Verdict. An accepted Iteration requires `measured_after ⊇ measured_before` (recorded per-Iteration as `measured_rules`); dropping a rule from the Score's denominator must never count as an improvement. Enforced by `check_invariants.py accept`. |

## Retired terms

Found in plans and Campaigns from before v3; do not use in new work.

| Term | Was | Replaced by |
|------|-----|-------------|
| **Weight** | The integer importance of a Commandment; Weights summed to 100. | Unweighted mean of Tablets. |
| **ScoreContribution** | A Commandment's own score from its hand-set curve. | The Commandment's Benchmark-relative score. |
| **Calibration** | Tuning Weights until the Score tracked the Judge. | The ValiditySuite and Benchmark-derived Budgets. |
| **Slot** | An annotated point on the public type surface that the v2 #27 scored. | #27's primitive signature (a parameter count). |
| **DomainSurfaceRatio** | The v2 #27 Metric: mean domain-richness across Slots. | #27's FlaggedShare. |
| **CommandmentResult** | The v2 per-rule result with its own score and Weight. | A Commandment row of a Tablet in the Verdict. |

## Status vocabulary

A Tablet's and a Commandment row's `status` is exactly one of: `measured`,
`not_measured`, `error`. See `spec.md` for semantics.

## Spelling

The codebase uses British spelling for "Normalisation" but otherwise follows the
authors' original terminology (e.g. "Law of Demeter", "command-query
separation", "cognitive complexity").
