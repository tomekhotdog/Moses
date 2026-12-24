# Moses — a code quality oracle for Python

![Moses](Moses.png)

**Moses reads a Python repository and tells you, deterministically, how well
it is designed: a Score from 0 to 100, a Grade, seven area scores, and every
finding located to the file and line, measured against 80 open-source
Python projects.**

No LLM, no network, no configuration required: the same code always gets the
same Verdict. Use it to audit an unfamiliar codebase, to gate a pull request
on "no new design problems", or to give a coding agent an impartial judge.

For a visual tour of how it works, see the explainer site:
<https://tomekhotdog.github.io/Moses/>.

## What it judges

34 **Commandments** distilled from Ousterhout (*A Philosophy of Software
Design*), Martin (*Clean Code*), McConnell (*Code Complete*), the Gang of
Four, the testing canon and the SlopCodeBench catalogue of agent-written
"slop". 33 are implemented. Each one finds located **Violations** — a
function over its complexity Budget, a swallowed exception, a cloned block,
an untested module — and belongs to one of seven **Tablets**:

| Tablet | What it looks for | Commandments |
|---|---|---|
| Complexity | long, deeply nested, cognitively complex functions and classes | 11, 12, 13, 14, 31 |
| Duplication | clones, pass-through methods, layers that add nothing, commented-out code | 3, 4, 16, 17 |
| ErrorHandling | swallowed failures, exceptions that should not exist, defensive noise | 6, 18, 32 |
| ModuleDesign | shallow modules, coupling, import cycles, low cohesion, Demeter, needless classes | 1, 2, 8, 21, 22, 28, 29, 30 |
| Clarity | naming, scope, mutation, magic numbers, primitive obsession, command–query separation | 5, 9, 10, 15, 23, 24, 25, 27 |
| Hygiene | unsafe calls, dead code, comments that don't earn their place | 7, 33, 34 |
| Tests | untested modules, tests that assert nothing, surviving mutants (`--deep`) | 20, 26 (19 planned) |

[`docs/commandments.md`](docs/commandments.md) explains each rule: what it
flags, why, and its Budget.

## How the Score works

For each Tablet, Moses measures the **share of your code its Commandments
flag** — counted in statements, never lines, so formatting cannot move it —
and places that share among the 80 **Benchmark** repositories (services,
libraries and tools such as django, fastapi, sqlalchemy, saleor, black and
pydantic). A Tablet score of 50 means "as good as the median Benchmark
project"; 95 means as good as the best of them.

```
Score = mean of the seven Tablet scores        A ≥ 80 · B ≥ 65 · C ≥ 50 · D ≥ 35 · E ≥ 20 · F
```

Every threshold ("a function over 30 statements is long") is itself taken
from the Benchmark — the 80th percentile of real code — not from taste
alone.

## Does it measure quality?

Moses ships the evidence and gates on it (`python -m evals.validity --gate`):

- **It agrees with an independent measure.** Across all 80 Benchmark
  repositories, Moses' Complexity ranks correlate with
  [SlopCodeBench](https://arxiv.org/abs/2603.24755)'s erosion score at
  **Spearman ρ = 0.88**, and its Duplication ranks with SlopCodeBench's clone
  ratio at **ρ = 0.75** (measured with
  [`scb-check`](https://github.com/gabeorlanski/scb-check) 0.2.0 on exactly
  the files Moses judges; benchmark code at
  [SprocketLab/slop-code-bench](https://github.com/SprocketLab/slop-code-bench)).
- **It cannot be fooled by layout.** Reformatting the code changes no
  share; splitting a complex function into private helpers does not lower
  its complexity; padding with blank lines or comments dilutes nothing.
- **Each Tablet sees its own smell.** Injecting a smell (a clone, a
  swallowed exception, a god module, …) into clean code lowers exactly the
  right Tablet and moves no other by more than a point.
- **Idioms are not smells.** Abstract bases, Protocols, exception
  hierarchies, dataclasses and framework registration patterns produce no
  module-design findings.
- **It discriminates.** Every Tablet separates the Benchmark's better and
  worse quartiles by far more than a handful of findings.

## Install

Python 3.12+.

```bash
uv tool install git+https://github.com/tomekhotdog/Moses     # or: pipx install git+…
moses --help
```

For development: `git clone`, then `uv sync` and `uv run moses …`.

## Usage

### Judge a repository

```bash
moses judge path/to/repo                     # terminal report
moses judge path/to/repo --html report.html  # full report: Tablets, Hotspots, every Violation
moses judge path/to/repo --json verdict.json # the machine-readable Verdict
```

The report shows the Score, the seven Tablets with their worst Commandments,
**Hotspots** (the files that weigh most) and the worst Violations. Inside a
git repository Moses judges the files git lists; numbered migrations,
vendored trees and generated files are left out. You can judge a sub-path
(`moses judge src/myservice`) and it still finds the project's tests.

### Configure it (optional)

Configuration lives in the judged repository, in `pyproject.toml` (or a
`moses.toml`), found by walking up from the judged path:

```toml
[tool.moses]
tests = ["tests"]              # where the tests are (default: a name guess)
exclude = ["scripts/legacy"]   # gitignore-style globs
disable = [28]                 # Commandments to switch off

[tool.moses.rules.C11]
statement_budget = 40          # any rule's Budget, type-checked

[tool.moses.rules.C33]
application = true             # an application, not a library: flag public
                               # names and modules only tests use
```

A misspelt key or a wrong type is an error that names the key and the file.

### Gate a pull request

Save a Verdict on each side of a change and compare them:

```bash
moses judge . --json before.json      # on the base branch
moses judge . --json after.json       # on the change
moses compare before.json after.json  # exit 1 on any new Violation or a worse Tablet
```

`compare` matches Violations by a **Fingerprint** that survives code moving
up and down the file, and pairs a Violation that moved to another function
or file as a **Move**, so it reports only what the change introduced, what
it fixed, and how each Tablet moved. Its **held Score** divides the change's
flagged code by the base's size, so deleting dead code is not punished and
padding with clean code is not rewarded. It refuses to compare Verdicts made
with a different Moses version, Benchmark, configuration or scope (`--force`
overrides). For an absolute floor: `moses judge . --fail-under 60`.

### See the cliffs before you hit them

A few Budgets flag a whole module or class at once: one statement too few
in a module, and every public function in it is flagged. `headroom` lists
the modules and classes nearest those cliffs:

```bash
moses headroom .   # e.g. "#1 shallow_module  pkg/settlement.py  depth 2.80, Budget 2.8  1 statement fewer flags 14"
```

### Suppress a finding — visibly

```python
except Exception:  # moses: ignore[C18]   best effort: the cache is optional
    pass
```

A suppressed Violation leaves the Score but stays in the Verdict and in the
**strict Score** (`--strict` makes `--fail-under` use it). A bare
`# moses: ignore` is an error, and a suppression that no longer matches
anything is reported as stale.

### From Python

```python
import moses

before = moses.judge("path/to/repo")
# … change the code …
after = moses.judge("path/to/repo")
delta = moses.compare(before, after)
print(delta.render())          # new / fixed / moved / persisting Violations, held Score, Tablet movement
```

### Point an agent at a finding

```bash
moses prompt 12 path/to/repo   # a refactoring brief for Commandment 12, with its Violations there
```

### Deeper checks

`moses judge --deep` adds mutation testing (#20, needs the `mutation` extra
and mutmut 2): surviving mutants become Tests Violations. mutmut runs on a
temporary copy, never in your tree.

## The improvement Loop (experimental)

`moses loop` runs an autonomous improvement campaign: a coding agent (Claude
or Codex) is handed the Verdict and a brief, and its change is kept only if
the strict Score rose, no Violation was added, no rule stopped being
measured and nothing new was suppressed; otherwise it is reverted. It works
on a `moses/loop-*` branch in a separate worktree and does not run your
tests, so review what it produces.

```bash
moses loop watch path/to/repo     # launch a campaign with a live terminal dashboard
moses loop watch --demo           # the dashboard on a scripted fake campaign
```

`moses loop init | run | status | check | stop` drive it headless; the
dashboard needs the `tui` extra (`uv sync --extra tui`).

## Exit codes

| Command | 0 | 1 | 2 |
|---|---|---|---|
| `moses judge` | judged | Score under `--fail-under` | usage or configuration error, or nothing to measure |
| `moses compare` | nothing new, no Tablet worse | a new Violation or a worse Tablet | not comparable (without `--force`) or unreadable input |

## Developing Moses

```bash
uv sync
uv run pytest                                   # unit + integration tests
PYTHONPATH=src:. uv run python -m evals.validity --gate   # the validity evidence
uv run python -m evals.benchmark.build --jobs 4 # rebuild the 80-repository Benchmark (~15 min)
```

Changing a detector changes what the Benchmark measured: a test fails until
the Benchmark is rebuilt. Coding agents working on this repository should
read [`AGENTS.md`](AGENTS.md).

## Docs

- [`docs/spec.md`](docs/spec.md) — the specification: scoring, the Verdict, configuration, invariants
- [`docs/commandments.md`](docs/commandments.md) — every Commandment
- [`docs/language.md`](docs/language.md) — the vocabulary (Tablet, Violation, Span, FlaggedShare, …)
- [`docs/lessons.md`](docs/lessons.md) — design decisions and the reasons behind them
- [`docs/guides/lock-in.md`](docs/guides/lock-in.md) — after a campaign, the linter rules that keep its gains
- [`docs/research/2026-12-21-campaign-categories.md`](docs/research/2026-12-21-campaign-categories.md) — what one campaign fixed, by category, and which of it a lint rule can stop
