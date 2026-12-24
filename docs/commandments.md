# The 34 Commandments

Every **Commandment** is a detector: `detect(codebase, config)` returns its
**Violations** — each a reason tag, a file, a **Span** (`line`..`end_line`, sometimes
with a column naming one statement) and an enclosing symbol — or `None` when
there was nothing to look at (status `not_measured`). Each Commandment belongs
to exactly one of seven **Tablets**. A Tablet's **Metric** is its **FlaggedShare**: the
share of the source statements covered by the union of its Commandments'
unsuppressed Spans, so a statement flagged by three Commandments is charged
once (the Complexity Tablet weights functions by their **FunctionMass** instead,
and flags a function when its `def` line lies inside a Span). The FlaggedShare
is normalised against the 80-repository **Benchmark** into a Tablet score, and the
**Score** is the unweighted mean of the measured Tablet scores. Each Commandment
also gets its own score, the **Normalisation** of its own FlaggedShare; it is
reported, and does not enter the Score. All Commandments are equal — there are
no Weights — and every one runs unless disabled (`--disable N`, or `disable`
in `[tool.moses]`); #20 runs only with `--deep`, and #19
is planned and has no implementation. A **Budget** is a per-unit threshold in a
Commandment's `RuleConfig`; where the code records where its default came
from, it is given below.

The source of truth is the code: `src/moses/commandments/` (one module per
Commandment, whose docstring describes it in full), `src/moses/tablets.py`
(the Tablets and the FlaggedShare) and `src/moses/commandments/descriptions.py`
(names and sources).

Below, "the whole function" means from its `def` line to its last line, "the
`def` statement" its signature only (the `def` line through the line before
its body), and "own lines" all of a simple statement or the header of a
compound one. "p80 of the Benchmark" stands for the statement-weighted 80th
percentile of the pooled units of the 80-repository Benchmark (2026-12-11).

## Complexity

Population: every function and method, weighted by its FunctionMass
(`CC·√statements`, closures included). Every Span here is a whole function or
a whole class, so the function's mass is charged.

| # | Commandment | Source |
|---|-------------|--------|
| 11 | Small functions | Martin, Clean Code ch.3 |
| 12 | Low cognitive complexity | SonarSource; McConnell |
| 13 | Few parameters | Martin, Clean Code ch.3 |
| 14 | Shallow nesting | McConnell, Code Complete ch.19 |
| 31 | Contain class complexity | Martin (WMC); McConnell |

- **#11 Small functions** — a function or method (closures included) whose
  size in statements (its `def` and every statement under it, docstrings
  aside) is over the Budget. Reason `over_length`; Span the whole function.
  Budget `statement_budget = 30` (p80 of the Benchmark: 31).
- **#12 Low cognitive complexity** — a **FoldedFunction** (a top-level function or
  method with the private helpers used only on its behalf, their complexity
  counting as its own) whose max(cognitive, cyclomatic) is at or above the
  Budget. Reasons `over_budget` (Span the whole function) and
  `folded_into_over_budget` (one per folded helper, Span the whole helper), so
  splitting a function does not hide it. Budget `violation_threshold = 30`
  (p80 of the Benchmark: 28).
- **#13 Few parameters** — a function or method (dunders aside) with at least
  the Budget's number of parameters, `self`/`cls` aside, `*args`/`**kwargs`
  counted. Reason `too_many_parameters`; Span the whole function. Budget
  `violation_threshold = 4` (flagged at or above; no source recorded).
- **#14 Shallow nesting** — a function whose deepest nesting of control
  structures (`if`, `for`, `while`, `try`, `with`, `match`; an `if`/`elif`
  chain is one level) is at or above the Budget. Reason `too_deep`; Span the
  whole function. Budget `violation_threshold = 4` (p80 of the Benchmark is 3;
  4 is the first Budget that leaves 80% of statements unflagged).
- **#31 Contain class complexity** — a class whose WMC (sum of the cyclomatic
  complexity of its own methods) is over the Budget. Reason
  `class_too_complex`; Span the whole class, which charges every method in
  it. Budget `floor = 120.0` (p80 of the Benchmark: 118).

## Duplication

| # | Commandment | Source |
|---|-------------|--------|
| 3 | No pass-through methods | Ousterhout, APoSD ch.7 |
| 4 | Layers add abstraction | Ousterhout, APoSD ch.7 |
| 16 | DRY | Hunt & Thomas; Martin |
| 17 | No commented-out code | Martin, Clean Code ch.4 |

- **#3 No pass-through methods** — a function whose only statement calls a
  method on another object with exactly its own parameters, passed as plain
  names. Dunders, decorated functions and functions calling `super()` are
  left alone. Reason `pass_through`; Span the whole function. No Budget.
- **#4 Layers add abstraction** — a **DelegationWrapper**: a class that stores an
  injected object in `__init__` and forwards public methods to it under the
  same name. Reason `delegation_wrapper`; Span the whole class. Budgets
  `min_forwarders = 3` and `forward_fraction = 0.6` (of its public methods;
  no source recorded).
- **#16 DRY** — **Clones**: runs of sibling statements inside a function whose
  normalised syntax tree (names, literals and annotations taken out) occurs
  elsewhere in the **Codebase**; overlapping runs are merged into one Clone per
  copy. Module and class level are not searched. Reason `clone`; Span the
  copy's statements; detail `also_at` names another copy. Budget
  `min_clone_nodes = 30` (syntax nodes in the smallest run that counts).
- **#17 No commented-out code** — the largest stretch of a block of own-line
  comments that, uncommented, parses as Python and does something. Reason
  `commented_out_code`; Span the stretch of comment lines (charged one
  statement per comment line). Budget `min_run = 2` (comment lines).

## ErrorHandling

| # | Commandment | Source |
|---|-------------|--------|
| 6 | Define errors out of existence | Ousterhout, APoSD ch.10 |
| 18 | No empty catch blocks | McConnell; Martin |
| 32 | Defensive noise | Ousterhout, APoSD ch.10; Martin |

- **#6 Define errors out of existence** — per function, on its own
  statements. `mixed_none_return`: some `return` gives a value and another
  `None`, unless the return annotation admits `None`, the function is a
  generator, or the `return None` sits under `if <parameter> is None:`.
  `wide_raise_surface`: the function itself raises at least the Budget's
  number of distinct exception types (re-raising a bound name is not a new
  type). Span of both: the whole function. Budget `raise_budget = 3`
  (flagged at or above; no source recorded).
- **#18 No empty catch blocks** — an `except` handler that makes the failure
  disappear: `empty_handler` (only `pass` or `...`), `only_logs` (only log or
  `print` calls), `returns_default` (returns a string, number or empty
  container a caller cannot tell from a result), `broad_no_reraise` (bare
  `except:` or `Exception`/`BaseException`, neither re-raising, exiting nor
  handing the exception on). Span of each: the handler, `except` line to the
  end of its body. No Budget.
- **#32 Defensive noise** — guards against what there is no reason to expect.
  `try_heavy`: a function with at least `try_budget` `try` statements of its
  own that catch something (Span the whole function). `chained_get`:
  `d.get(k, {}).get(…)` (Span the chain). `isinstance_ladder`: an `if`/`elif`
  chain with at least `ladder_budget` arms testing `isinstance` (Span the
  whole chain). Budgets `try_budget = 3`, `ladder_budget = 3` (no source
  recorded).

## ModuleDesign

| # | Commandment | Source |
|---|-------------|--------|
| 1 | Deep modules | Ousterhout, APoSD ch.4 |
| 2 | Loose coupling | Ousterhout; GoF |
| 8 | Dependency architecture | Martin, ADP; Ousterhout ch.3 |
| 21 | Cohesive classes | Martin (LCOM); GoF |
| 22 | Law of Demeter | Lieberherr; Martin |
| 28 | Program to interfaces | GoF; DIP |
| 29 | Composition over inheritance | GoF, Design Patterns |
| 30 | Pattern parsimony | GoF; Ousterhout |

- **#1 Deep modules** — a module whose depth (statements over public surface,
  Σ(1 + parameters) of the functions a caller can reach) is below the Budget.
  Overloads, abstract methods, property setters/deleters, functions
  registered on a module object and methods implementing a contract of the
  Codebase add no surface. Reason `shallow_module`; one Violation per surface
  function, Span its `def` statement. Budget `depth_budget = 2.8` (the
  Benchmark's statement-weighted 90th percentile, 2.82: at the 80th, 3.5, the
  Idioms check failed on exception hierarchies and contract implementations).
- **#2 Loose coupling** — a class referring to more than the Budget's number
  of distinct imported names (CBO; `typing`, `typing_extensions` and
  `collections.abc` names aside). Reason `high_coupling`; one Violation per
  statement of the class that uses a counted name itself, Span that
  statement's own lines. Budget `floor = 23.0` (p80 of the Benchmark: 23).
- **#8 Dependency architecture** — on the in-codebase **ImportGraph** (rooted
  module names, `TYPE_CHECKING` imports aside). `cycle`: each import of
  another member of an import cycle. `fan_out`: each counted import of a
  module importing more than `fanout_budget` modules (a package `__init__`
  gathering its own subtree does not count). `god_module`: each counted
  import of a module whose fan-in + fan-out is over `god_threshold` with
  fan-out at least `god_min_fanout`. Span of each: the import statement.
  Budgets `fanout_budget = 13` (p80 of the Benchmark: 13), `god_threshold =
  24` (p80 of the Benchmark: 24), `god_min_fanout = 3` (no source recorded).
- **#21 Cohesive classes** — a standalone, top-level, non-data,
  non-abstract class whose instance methods fall into more than one LCOM4
  component (methods tied by a shared attribute, by naming each other, or by
  attributes `__init__` derives from one argument). Reason `low_cohesion`;
  Span the whole class. No Budget.
- **#22 Law of Demeter** — a call with two or more attributes between its
  root name and the method called (`order.customer.wallet.charge()`), not
  rooted on an import or a class of the file, not through a fluent name, not
  ending in a method of a plain value (`get`, `items`, `strip`…). Reason
  `deep_chain`; Span the call's lines. No **RuleConfig** Budget (the module
  constant `VIOLATION_DEPTH = 2`).
- **#28 Program to interfaces** — a parameter annotated with a concrete
  behaviour class of the Codebase (resolved by **ClassIndex**), when the Codebase
  has a contract (ABC or Protocol). Reason `concrete_dependency`; one
  Violation per such parameter, Span the `def` statement. Budget
  `min_behavior_methods = 2` (non-dunder methods that make a class
  behaviour; no source recorded).
- **#29 Composition over inheritance** — a class with more than the Budget's
  number of in-Codebase classes above it (exception classes and nested
  classes not judged). Reason `deep_inheritance`; Span the header of the
  `class` statement (first decorator to the colon). Budget `budget = 2.0`
  (p80 of the Benchmark: 2).
- **#30 Pattern parsimony** — over-engineering. `tiny_class`: a **TinyClass**, a
  function in disguise (an `__init__` that only stores its arguments, one
  method that changes nothing, no base, no subclass, asked for by no
  parameter). `lone_abstraction`: a **LoneAbstraction**, an ABC with at most one
  subclass that no parameter asks for. Span of both: the whole class. Budget
  `tiny_method_max = 1` (named methods a TinyClass may have; a forwarder to
  another of its methods, what #3 flags, does not count).

## Clarity

| # | Commandment | Source |
|---|-------------|--------|
| 5 | Pull complexity downward | Ousterhout, APoSD ch.8 |
| 9 | Meaningful names | Martin, Clean Code ch.2 |
| 10 | One name per concept | Martin, Clean Code ch.2 |
| 15 | Command-query separation | Meyer; Martin |
| 23 | Narrow variable scope | McConnell, Code Complete ch.10 |
| 24 | Prefer immutability | Effective Java; FP practice |
| 25 | No magic numbers | Martin; McConnell |
| 27 | Data over primitives | Fowler, primitive obsession |

- **#5 Pull complexity downward** — a public function (not a closure, not an
  override of a Codebase method) whose caller must supply more than the
  Budget's number of arguments (no default, `*args`/`**kwargs` and
  `self`/`cls` aside). Reason `too_many_required`; Span the `def` statement.
  Budget `required_budget = 3` (at 2 it ordered the **Corpus** pairs 2 right and
  7 wrong).
- **#9 Meaningful names** — non-test files. `cryptic_name`: a one-letter
  local (not `_`) whose live range is over `live_range_budget` statements
  (Span the statement of its first binding). `short_public_name`: a
  module-level public function or class named with fewer than
  `min_public_name_len` characters (Span the `def` or `class` statement).
  Budgets `live_range_budget = 6` (p80 of the Benchmark: 6),
  `min_public_name_len = 3` (no source recorded).
- **#10 One name per concept** — in five synonym clusters (get/fetch/retrieve,
  create/make/build, delete/remove/destroy, find/search/lookup,
  update/modify/change), each public function of a non-test file whose verb
  is not its cluster's convention (the verb most used). Reason
  `mixed_synonyms`; Span the `def` statement. No Budget.
- **#15 Command-query separation** — a function that returns a value and
  changes state outliving the call (an attribute or item of something it did
  not make, or a `global`/`nonlocal` name). `return self` and returning the
  changed object are not answers. Reason `mixed_command_query`; Span the
  whole function. No Budget.
- **#23 Narrow variable scope** — a local whose live range (statements from
  its first binding to its last use) is over the Budget. Reason
  `long_lived_local`; Span the statement of its first binding. Budgets
  `gap_budget = 10` and `measure = "live_range"` (or `"first_read"`, the gap
  to its first read); the live range ordered 23 of 24 Corpus pairs right at
  10, the first read 19.
- **#24 Prefer immutability** — a plain assignment to a local that another
  plain assignment already bound on a path reaching it (exclusive branches,
  and paths ended by `return`/`raise`, are told apart). Reason
  `reassigned_local`; Span the reassigning statement. No Budget.
- **#25 No magic numbers** — a statement of a non-test file holding a numeric
  literal outside `allowed`, unless the number is being named (an UPPER_CASE
  or annotated module/class-level assignment, a framework field's keyword) or
  counted (a default, `range` arguments, slice bounds). Reason
  `magic_number`; Span the statement's own lines. Budget `allowed =
  frozenset({0, 1, -1})`.
- **#27 Data over primitives** — the signature of a public function of a
  non-test file (closures and property accessors aside). `untyped_signature`:
  a parameter without an annotation. `primitive_signature`: every parameter
  annotated and more than `primitive_budget` of them **Primitives**. Span of
  both: the `def` statement. Budget `primitive_budget = 2` (p80 of the
  Benchmark: 2).

## Hygiene

| # | Commandment | Source |
|---|-------------|--------|
| 7 | Code hygiene | PEP 257; Effective Python; McConnell |
| 33 | Dead code | Fowler, Refactoring; Martin |
| 34 | Comments earn their place | Martin, Clean Code ch.4; Ousterhout ch.12 |

- **#7 Code hygiene** — non-test files. `resource_unsafe` (`open(…)` or
  `.acquire()` outside a `with`), `import_side_effect` (a module-level
  statement doing work at import time), `unused_import`, and
  `dangerous_construct` (`eval`/`exec`, `shell=True`, a mutable default
  argument). Span of each: the one line the finding starts on. No Budget.
- **#33 Dead code** — `unreachable`: statements after a `return`, `raise`,
  `continue` or `break` in the same block (Span those statements).
  `unused_private`: a module-level private function or class nothing refers
  to (Span the whole definition). `unused_parameter`: a parameter a
  module-level function never reads, when the Codebase calls it and never
  hands it on (Span the parameter). With `application = true` (an
  **Application**; off by default, since a library's public names are its
  API), also `unused_public`: a public function, class, or method of a class
  with no base but `object`, that no non-test file refers to (Span the
  definition, detail `tests`: how often tests refer to it); and
  `orphan_module`: a module of a regular package no other non-test module
  imports or names in a string (Span the module). No Budget.
- **#34 Comments earn their place** — `restates_code` (a one-line comment
  that only narrates the names of the statement below it), `banner` (a rule
  of punctuation), `todo_debris` (`TODO`, `FIXME`, `XXX`, `HACK`),
  `unexplained_suppression` (a bare `# noqa` or `# type: ignore`). Span of
  each: the comment's line. No Budget.

## Tests

The Tests Tablet's Commandments see the whole Codebase, test files included,
but its population is still the source statements: it measures how much of
the source no asserting test speaks for. Violations in test files are
reported and weigh nothing.

| # | Commandment | Source |
|---|-------------|--------|
| 19 | Test isolation | Martin, Clean Code ch.9 |
| 20 | Mutation kill rate | Mutation testing literature |
| 26 | Test health | testing canon; Beck |

- **#19 Test isolation** — planned; no implementation, never measured.
- **#20 Mutation kill rate** — runs only with `--deep`. Runs `mutmut run` and
  `mutmut junitxml` in the Codebase's root; each surviving mutant becomes a
  Violation, reason `surviving_mutant`, whose Span is the statement on the
  mutated line. `None` when mutmut is not installed or made no mutant. No
  Budget.
- **#26 Test health** — `untested_module`: a source module that no asserting
  test reaches: by importing it, by taking a name re-exported from it
  (followed re-export by re-export to the module that defines it), or
  through its only importer, when that one source module (package
  `__init__` files aside) is reached (Span the module, line 1 to its last
  statement; with no test at all, every module is flagged and the share is
  1.0). `no_assertions`: a test
  function that asserts nothing, directly or through an asserting or
  `check*` helper (Span the whole test; in a test file, so weightless). No
  Budget.

## Per-rule briefs

What each rule is for, the shape to aim at and how to fix a Violation are in
the briefs at [`docs/commandments/NN-*.md`](commandments/) (#1–#31). `moses
prompt <N>` prints the curated brief for Commandment N from
`src/moses/data/commandment_prompts.toml`, and with a path, its standing and
Violations in that tree.
