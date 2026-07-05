# Commandments v2 Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use tomek-superpowers:build to implement this plan task-by-task.

**Goal:** Implement the six v2 rules (7 hygiene, 8 dependency architecture, 26 test health, 9 names, 10 one-name-per-concept, 28 program-to-interfaces), reusing slots 7/8/26, all in MVP at existing weights; add the multi-file Projects Stratum; sweep the docs.

**Architecture:** Each rule is a standard `Commandment` subclass (frozen `RuleConfig`, `evaluate(codebase, config)`, reason-tagged violations, `self.not_measured()` early exit). #8 introduces the first cross-file analysis via a new `_import_graph.py` helper. #28 consumes helpers promoted from C30/C27 into `_ast_helpers.py`. Weights are untouched (7:2, 8:3, 26:3, 9:3, 10:2, 28:3 already present; sum stays 100).

**Tech Stack:** Python 3.12, stdlib `ast`, pytest. Run everything with `uv run …` (sandbox disabled — see docs/lessons.md).

**Design:** `docs/plans/2026-07-03-commandments-v2-design.md`

**Conventions every task follows** (from the existing 24 rules — see `c30_pattern_parsimony.py` as reference):
- Rule module: docstring with metric+curve, `NUMBER`, `NAME`, frozen `RuleConfig`, private helpers, `class X(Commandment)` with `number/name/RuleConfig` and `evaluate`.
- Registration per rule: import + instance in `src/moses/commandments/__init__.py` `ALL_COMMANDMENTS`; rename the slot's entry in `descriptions.py`; add the number to `MVP_COMMANDMENTS` in `config.py`; add a one-line hint in `prompts.py` `HINTS` and a brief in `src/moses/data/commandment_prompts.yaml`.
- Tests: bespoke snippets via a `_cb(text)` helper (`Codebase(root=Path("."), files=[SourceFile(path=Path("m.py"), relpath="m.py", text=text)])`), red-before-green, assert on `detail`/`violations[*]["reason"]`/`status`, never on exact scores.
- Every task ends: full `uv run pytest` green, commit with the given message + `Co-Authored-By: Claude Fable 5 <noreply@anthropic.com>` trailer, staging **explicit paths only** (never `git add -A` — concurrent sessions share this tree).

Baseline before this plan: 248 passed, 1 skipped.

---

### Task 1: #26 Test Health + keyset-consistency test ✅ COMPLETE (df03506 + review comments; spec + quality review passed)
**Depends on:** none

**Files:**
- Create: `src/moses/commandments/c26_test_health.py`
- Modify: `src/moses/commandments/__init__.py`, `src/moses/commandments/descriptions.py`, `src/moses/config.py` (MVP set only), `src/moses/prompts.py`, `src/moses/data/commandment_prompts.yaml`
- Test: `tests/unit/test_c26_test_health.py` (create), `tests/unit/test_loader_config_models.py` (add keyset test)

**Step 1: Failing tests** (`tests/unit/test_c26_test_health.py`):

```python
"""C26 test health: a test-free codebase must never grade well."""

from __future__ import annotations

from pathlib import Path

from moses.commandments.c26_test_health import TestHealth, RuleConfig
from moses.models import Codebase, SourceFile


def _cb(files: dict[str, str]) -> Codebase:
    return Codebase(
        root=Path("."),
        files=[SourceFile(path=Path(rel), relpath=rel, text=text) for rel, text in files.items()],
    )


SRC = "def add(a, b):\n    return a + b\n"
GOOD_TEST = "def test_add():\n    assert 1 + 1 == 2\n    assert 2 + 2 == 4\n"
LAZY_TEST = "def test_add():\n    print('looks fine')\n"


def test_zero_tests_is_measured_score_zero():
    r = TestHealth().evaluate(_cb({"src/m.py": SRC}), RuleConfig())
    assert r.status == "measured"          # NEVER not_measured — spec invariant 6
    assert r.score_contribution == 0.0
    assert r.detail["test_loc"] == 0


def test_healthy_ratio_scores_high():
    r = TestHealth().evaluate(_cb({"src/m.py": SRC, "tests/test_m.py": GOOD_TEST}), RuleConfig())
    assert r.status == "measured"
    assert r.score_contribution > 80


def test_assert_free_tests_are_flagged():
    r = TestHealth().evaluate(_cb({"src/m.py": SRC, "tests/test_m.py": LAZY_TEST}), RuleConfig())
    assert any(v["reason"] == "no_assertions" for v in r.violations)
    good = TestHealth().evaluate(_cb({"src/m.py": SRC, "tests/test_m.py": GOOD_TEST}), RuleConfig())
    assert r.score_contribution < good.score_contribution


def test_empty_codebase_not_measured():
    r = TestHealth().evaluate(_cb({}), RuleConfig())
    assert r.status == "not_measured"
```

Keyset test appended to `tests/unit/test_loader_config_models.py`:

```python
def test_rule_tables_are_consistent():
    from moses.commandments import ALL_COMMANDMENTS
    from moses.commandments.descriptions import DESCRIPTIONS
    assert set(WEIGHTS) == set(DESCRIPTIONS)
    assert {c.number for c in ALL_COMMANDMENTS} <= set(DESCRIPTIONS)
    assert MVP_COMMANDMENTS <= {c.number for c in ALL_COMMANDMENTS}
```

Note: the last assertion FAILS until this task lands (26 joins MVP only together with its implementation) — that is the red step. Run: `uv run pytest tests/unit/test_c26_test_health.py tests/unit/test_loader_config_models.py -q` → import error + failures.

**Step 2: Implementation** (`c26_test_health.py`):

```python
"""Commandment 26 — Test health.

A test-free codebase must never grade well: zero tests is MEASURED with score
0, never not_measured (spec invariant 6). Score blends the test/source
non-blank-LOC ratio (saturating at full_credit_ratio) with assertion density
across test functions. Metric: the ratio.
"""

from __future__ import annotations

import ast
from dataclasses import dataclass

from ..models import CommandmentResult
from ._ast_helpers import clamp, iter_functions, parse_file
from .base import Commandment

NUMBER = 26
NAME = "Test health"


@dataclass(frozen=True)
class RuleConfig:
    full_credit_ratio: float = 0.5   # test LOC / source LOC at which the ratio signal saturates
    ratio_weight: float = 0.7
    assert_weight: float = 0.3
    asserts_per_test_budget: float = 1.0


def _assert_count(node) -> int:
    """assert statements, unittest-style self.assert*(...), and pytest.raises."""
    count = 0
    for n in ast.walk(node):
        if isinstance(n, ast.Assert):
            count += 1
        elif isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute):
            if n.func.attr.startswith("assert") or n.func.attr == "raises":
                count += 1
    return count


class TestHealth(Commandment):
    number = NUMBER
    name = NAME
    RuleConfig = RuleConfig

    def evaluate(self, codebase, config: RuleConfig) -> CommandmentResult:
        sources = [f for f in codebase.files if not f.is_test]
        tests = [f for f in codebase.files if f.is_test]
        if not sources and not tests:
            return self.not_measured()

        src_loc = sum(f.non_blank_loc for f in sources)
        test_loc = sum(f.non_blank_loc for f in tests)
        ratio = test_loc / src_loc if src_loc else 1.0
        s_ratio = clamp(100.0 * min(1.0, ratio / config.full_credit_ratio))

        violations = []
        assert_counts = []
        for f in iter_functions(codebase):
            if not f.file.is_test or not f.name.startswith("test"):
                continue
            n = _assert_count(f.node)
            assert_counts.append(n)
            if n == 0:
                violations.append(
                    {"file": f.file.relpath, "line": f.lineno,
                     "function": f.qualname or f.name, "reason": "no_assertions"}
                )
        if assert_counts:
            density = sum(assert_counts) / len(assert_counts)
            s_assert = clamp(100.0 * min(1.0, density / config.asserts_per_test_budget))
        else:
            s_assert = 0.0

        score = clamp(config.ratio_weight * s_ratio + config.assert_weight * s_assert)

        return CommandmentResult(
            number=NUMBER,
            name=NAME,
            metric=round(ratio, 3),
            score_contribution=score,
            status="measured",
            detail={"test_loc": test_loc, "source_loc": src_loc,
                    "test_functions": len(assert_counts),
                    "s_ratio": round(s_ratio, 2), "s_assert": round(s_assert, 2)},
            violations=violations[:50],
        )
```

Registration: `descriptions.py` line 36 → `26: ("Test health", "testing canon; Beck")`. `config.py` MVP set: add `26`. `__init__.py`: `from .c26_test_health import TestHealth` + `TestHealth(),` in the list. `prompts.py` HINTS: `26: "Add tests: cover source with asserting test functions."`. YAML `"26"` brief: 4–6 lines in the file's established shape (look at key `"18"` for the format): goal = raise test/source ratio and assertion density; tactics = add pytest tests next to uncovered public functions, one behavior per test, real asserts.

**Step 3:** `uv run pytest tests/unit/test_c26_test_health.py tests/unit/test_loader_config_models.py -q` → PASS. Full suite → PASS (existing fixture tests are unaffected: bad/good fixtures have no test files, so C26 scores 0 for both — directional assertions hold).

**Step 4: Commit** `feat(c26): test health — zero tests never grades well` (stage the 7 touched files explicitly).

### Task 2: #7 Code Hygiene ✅ COMPLETE (78b70fa + review fixes; spec + quality review passed; slope amended 30→8, docstring population narrowed, __future__/builtins.eval/.acquire precision fixes)
**Depends on:** Task 1 (shared registration files; sequential to avoid conflicts)

**Files:**
- Create: `src/moses/commandments/c07_code_hygiene.py`
- Modify: the same five registration files
- Test: `tests/unit/test_c07_code_hygiene.py` (create)

**Step 1: Failing tests** — one snippet per reason tag, asserting `violations[*]["reason"]`:

```python
"""C7 code hygiene: reason-tagged practical hygiene violations per kLOC."""
# _cb helper as in test_c26 (single-file version, relpath "m.py")

MISSING_DOC = "def api(x):\n    return x\n"
HAS_DOC = 'def api(x):\n    """Doc."""\n    return x\n'
UNSAFE_OPEN = "def r(p):\n    f = open(p)\n    return f.read()\n"
SAFE_OPEN = "def r(p):\n    with open(p) as f:\n        return f.read()\n"
IMPORT_EFFECT = "import os\nprint('loading')\nX = 1\n"
UNUSED_IMPORT = "import os\nimport sys\nprint(sys.argv)\n"
DANGEROUS = "def f(x, acc=[]):\n    eval(x)\n    return acc\n"

def test_missing_docstring_flagged():        # reason == "missing_docstring", HAS_DOC clean
def test_open_outside_with_flagged():        # reason == "resource_unsafe", SAFE_OPEN clean
def test_import_side_effect_flagged():       # reason == "import_side_effect" on the print, X = 1 clean
def test_unused_import_flagged():            # reason == "unused_import" names os, not sys
def test_dangerous_constructs_flagged():     # reasons {"dangerous_construct"} cover eval + mutable default (2 violations)
def test_clean_module_scores_100():          # HAS_DOC with docstring'd module → no violations
```

(Write each test fully in the file; the sketch above pins the required assertions.)

**Step 2: Implementation** — module with five small detector functions, each returning `(lineno, name)` tuples; evaluate walks **non-test** files only, tags reasons, `m = len(violations) / kloc`, `score = clamp(100 - config.slope * m)`, `RuleConfig(slope: float = 30.0)`. Detector specs (complete logic, implement exactly):

- `_missing_docstrings(tree)`: module-level `FunctionDef/AsyncFunctionDef/ClassDef` where `not is_private(name) and not is_dunder(name) and ast.get_docstring(node) is None`. Module-level only — methods are out of scope v2.
- `_unsafe_opens(tree)`: collect every `ast.Call` with `func == Name("open")`; safe iff it is some `ast.withitem.context_expr` (walk `ast.With/AsyncWith` items first into a `safe` id-set, then flag the rest).
- `_import_side_effects(tree)`: iterate `tree.body`; allowed statement types: `Import, ImportFrom, FunctionDef, AsyncFunctionDef, ClassDef, Assign, AnnAssign, AugAssign, Assert, Pass`; allowed `Expr` only when its value is a `Constant` (docstring); allowed `If` when its test mentions `__name__` or `TYPE_CHECKING` (walk the test for those identifiers); allowed `Try` when every statement in its body is an import (the try/except-import idiom). Everything else at module level → violation at that statement's lineno.
- `_unused_imports(tree, relpath)`: skip files whose basename is `__init__.py` (re-export idiom) and any file containing `import *`. Bind names: `alias.asname or alias.name.split(".")[0]`. Used names: all `ast.Name` ids + `ast.Attribute` value-chain roots + names appearing in string annotations. Flag bound-but-unused.
- `_dangerous(tree)`: calls to bare `Name` `eval`/`exec`; any call with keyword `shell=True` (value is `Constant(True)`); function defs whose `defaults`/`kw_defaults` contain `ast.List/ast.Dict/ast.Set` or `Call(Name in {"list","dict","set"})` → mutable default.

Registration: `descriptions.py` → `7: ("Code hygiene", "PEP 257; Effective Python; McConnell")`; MVP add 7; HINTS `7: "Docstring public APIs; with-blocks for resources; no import-time effects, unused imports, or eval/exec."`; YAML brief.

**Step 3:** targeted tests PASS → full suite. Expect movement risk: Moses' own source is judged in `test_cli`-style integration tests only by exit code (grade A/B/C all exit 0) — verify nothing asserts exact scores. If a fixture-based directional test breaks, inspect before touching (report, don't weaken).

**Step 4: Commit** `feat(c07): code hygiene — docstrings, resources, import effects, dead imports, footguns`

### Task 3: `_import_graph.py` + #8 Dependency Architecture ✅ COMPLETE (bab6822 + 68d2e66 + bdcd988 + effective-fanout fix; spec + quality review passed. Amendments: god_min_fanout gate; package-__init__ relative-import resolution; own-subtree-only fan-out exemption for inits — cross-package init hubs count)
**Depends on:** Task 2

**Files:**
- Create: `src/moses/commandments/_import_graph.py`, `src/moses/commandments/c08_dependency_architecture.py`
- Modify: the five registration files; `_ast_helpers.py` docstring convention line → "Commandment files import only from helper modules (`_ast_helpers`, `_import_graph`) + models."
- Test: `tests/unit/test_import_graph.py`, `tests/unit/test_c08_dependency_architecture.py` (create both)

**Step 1: Failing tests.** `test_import_graph.py`: multi-file `_cb` helper (as Task 1); assert `build_graph` resolves absolute imports (`import pkg.b` from `pkg/a.py` → edge a→b), relative imports (`from . import b`, `from .b import x`, `from ..pkg import c`), ignores stdlib/external names, and `cycles(graph)` finds `[{a, b}]` for a↔b and `[]` for a→b→c. `test_c08...py`: cycle codebase scores < acyclic; violation `reason == "cycle"` with `members`; single-module codebase → `not_measured`; god-module fixture (one module imported by 6 and importing 7 with `god_threshold=12`) → `reason == "god_module"`.

**Step 2: Implementation.** `_import_graph.py` (complete):

```python
"""Cross-file import graph for in-codebase modules.

Modules are dotted names derived from relpaths (foo/bar.py -> foo.bar,
foo/__init__.py -> foo). Only edges between in-codebase modules are kept.
"""

from __future__ import annotations

import ast

from ._ast_helpers import parse_file


def module_name(relpath: str) -> str:
    parts = relpath[:-3].replace("\\", "/").split("/")  # strip .py
    if parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts)


def _resolve(imp: ast.stmt, current: str, known: set[str]) -> set[str]:
    """Resolve one Import/ImportFrom to the in-codebase modules it targets."""
    targets: set[str] = set()
    if isinstance(imp, ast.Import):
        candidates = [a.name for a in imp.names]
    elif isinstance(imp, ast.ImportFrom):
        if imp.level:  # relative: climb `level` packages from the current module
            base = current.split(".")
            base = base[: len(base) - imp.level] if len(base) >= imp.level else []
            prefix = ".".join(base + ([imp.module] if imp.module else []))
        else:
            prefix = imp.module or ""
        # `from p import x` may target module p.x or name x inside module p.
        candidates = [prefix] + [f"{prefix}.{a.name}" if prefix else a.name for a in imp.names]
    else:
        return targets
    for cand in candidates:
        probe = cand
        while probe:  # longest in-codebase prefix wins
            if probe in known:
                targets.add(probe)
                break
            probe = probe.rpartition(".")[0]
    return targets


def build_graph(codebase) -> dict[str, set[str]]:
    modules = {module_name(f.relpath): f for f in codebase.files}
    graph: dict[str, set[str]] = {m: set() for m in modules}
    known = set(modules)
    for mod, source in modules.items():
        tree = parse_file(source)
        if tree is None:
            continue
        for node in ast.walk(tree):
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                graph[mod] |= _resolve(node, mod, known) - {mod}
    return graph


def cycles(graph: dict[str, set[str]]) -> list[set[str]]:
    """Tarjan SCCs with more than one member (iterative)."""
    index: dict[str, int] = {}
    low: dict[str, int] = {}
    on_stack: set[str] = set()
    stack: list[str] = []
    sccs: list[set[str]] = []
    counter = 0

    def strongconnect(root: str) -> None:
        nonlocal counter
        work = [(root, iter(sorted(graph[root])))]
        index[root] = low[root] = counter
        counter += 1
        stack.append(root)
        on_stack.add(root)
        while work:
            node, it = work[-1]
            advanced = False
            for succ in it:
                if succ not in index:
                    index[succ] = low[succ] = counter
                    counter += 1
                    stack.append(succ)
                    on_stack.add(succ)
                    work.append((succ, iter(sorted(graph[succ]))))
                    advanced = True
                    break
                if succ in on_stack:
                    low[node] = min(low[node], index[succ])
            if advanced:
                continue
            work.pop()
            if work:
                parent = work[-1][0]
                low[parent] = min(low[parent], low[node])
            if low[node] == index[node]:
                scc: set[str] = set()
                while True:
                    w = stack.pop()
                    on_stack.discard(w)
                    scc.add(w)
                    if w == node:
                        break
                if len(scc) > 1:
                    sccs.append(scc)

    for m in sorted(graph):
        if m not in index:
            strongconnect(m)
    return sccs
```

`c08_dependency_architecture.py`: `RuleConfig(fanout_budget: int = 8, god_threshold: int = 12, slope: float = 150.0)`. Evaluate: `graph = build_graph(codebase)`; `not_measured` if `len(graph) <= 1`. fan_in computed by inverting the graph. Implicated modules = union of cycle members, fan-out > budget, (fan_in+fan_out) > god_threshold. `m = implicated / len(graph)`; `score = clamp(100 - slope * m)`. Violations: one per cycle `{"file": <relpath of first member alphabetically>, "line": 1, "reason": "cycle", "members": sorted(scc)}`; one per offending module for `"fan_out"` / `"god_module"` with the counts in the dict. Registration: `8: ("Dependency architecture", "Martin, ADP; Ousterhout ch.3")`; MVP add 8; HINT `8: "Break import cycles; shrink god modules and excessive fan-out."`; YAML brief.

**Step 3:** targeted PASS → full suite. Note: Moses' own `src/moses` has no cycles (commandments import only helpers + models) — dogfood check in Task 10 confirms.

**Step 4: Commit** `feat(c08): dependency architecture — import cycles, fan-out, god modules`

### Task 4: promote contract helpers + #28 Program to Interfaces ✅ COMPLETE (82492fa + doc fixes; spec + quality review passed; gaming/boundary notes added to c28, vestigial c30 wrapper inlined)
**Depends on:** Task 3

**Files:**
- Modify: `src/moses/commandments/_ast_helpers.py` (add `base_names`, `decorator_names`, `is_abstraction` — moved verbatim from c30 minus underscores), `src/moses/commandments/c30_pattern_parsimony.py` (import them; delete local copies; keep behavior identical — the C30 test file is the regression net)
- Create: `src/moses/commandments/c28_program_to_interfaces.py`
- Modify: five registration files
- Test: `tests/unit/test_c28_program_to_interfaces.py` (create)

**Step 1: Failing tests:**

```python
CONCRETE_DEP = '''
from abc import ABC, abstractmethod

class Store(ABC):
    @abstractmethod
    def get(self, k): ...
    @abstractmethod
    def put(self, k, v): ...

class SqlStore(Store):
    def get(self, k): return 1
    def put(self, k, v): pass
    def vacuum(self): pass

def handler(store: SqlStore):     # depends on the concrete class
    return store.get(1)
'''

def test_concrete_param_flagged():           # violation reason == "concrete_dependency", names SqlStore
def test_contract_param_clean():             # same snippet with `store: Store` → no violations
def test_data_concept_param_not_flagged():   # param annotated with a @dataclass → clean (TinyTypes stay rewarded)
def test_no_contracts_not_measured():        # codebase with classes but zero ABC/Protocol → not_measured
```

**Step 2: Implementation.** `RuleConfig(slope: float = 150.0, min_behavior_methods: int = 2)`. Build from `iter_classes`: `contract_names` (via promoted `is_abstraction` or `"Protocol" in base_names`), `data_names` (dataclass-decorated / Enum-family / NamedTuple bases — reuse the exclusion logic shape from C30's `_is_excluded`), `concrete_behavior` = classes with ≥ `min_behavior_methods` non-dunder methods, not contracts, not data. `not_measured` if `contract_names` empty. For every function from `iter_functions` on non-test files, for every param annotation that is a bare `Name`/`Attribute`: if its name ∈ `concrete_behavior` → violation `{"file", "line", "function", "reason": "concrete_dependency", "annotation": name}`; denominator = params annotated with any in-codebase class name (concrete ∪ contract ∪ data). `m = flagged / max(1, denominator)`; `score = clamp(100 - slope * m)`; `not_measured` also when denominator is 0. Registration: `28: ("Program to interfaces", "GoF; DIP")` (name unchanged — already right); MVP add 28; HINT + YAML.

**Step 3:** targeted + full suite PASS (C30's tests prove the helper promotion preserved behavior).

**Step 4: Commit** `feat(c28): program to interfaces via shared contract detection`

### Task 5: #9 Meaningful Names + #10 One Name per Concept ✅ COMPLETE (521a2c6 + residual notes; spec + quality review passed. Amendments: budget 5→10, slope 40→8, comprehension scoping; c09/c10 pins added to Task 8 scope)
**Depends on:** Task 4

**Files:**
- Create: `src/moses/commandments/c09_meaningful_names.py`, `src/moses/commandments/c10_one_name_per_concept.py`
- Modify: five registration files (both rules at once — they're small)
- Test: `tests/unit/test_c09_c10_naming.py` (create)

**Step 1: Failing tests:** #9 — a single-char local spanning 12 lines is flagged (`reason == "cryptic_name"`), a 2-line `for i in range(3)` is not, a public `def go()` under 3 chars is flagged (`reason == "short_public_name"`), `id`-style idioms in comprehension scope are clean; #10 — a module exposing `get_user` and `fetch_account` is flagged (`reason == "mixed_synonyms"`, cluster listed), one exposing only `get_user`/`get_account` is clean; empty-population → `not_measured` for both.

**Step 2: Implementation.**

`c09`: `RuleConfig(live_range_budget: int = 5, min_public_name_len: int = 3, slope: float = 40.0)`. Per function (`iter_functions`, non-test): track single-char names' first-Store/last-use lines exactly like C23's `_local_live_ranges` walk (self-contained copy — the two rules measure different things and share only the walk shape); flag when `last - first > live_range_budget`, exempting `_`. Additionally flag module-level public defs/classes with `len(name) < min_public_name_len`. Metric: violations per kLOC over non-test files; `score = clamp(100 - slope * per_kloc)`.

`c10`: `RuleConfig(slope: float = 100.0)` and module constant:

```python
_SYNONYM_CLUSTERS: tuple[frozenset[str], ...] = (
    frozenset({"get", "fetch", "retrieve"}),
    frozenset({"create", "make", "build"}),
    frozenset({"delete", "remove", "destroy"}),
    frozenset({"find", "search", "lookup"}),
    frozenset({"update", "modify", "change"}),
)
```

Collect prefixes (`name.split("_")[0]`) of public functions/methods on non-test files. For each cluster, `used = cluster & prefixes`; cluster is *present* if `used`, *mixed* if `len(used) >= 2`. `not_measured` if no cluster present. `m = mixed / present`; `score = clamp(100 - slope * m)`; one violation per mixed cluster `{"file": first offender's file, "line": its lineno, "reason": "mixed_synonyms", "cluster": sorted(used)}`. Registration for both: `9: ("Meaningful names", "Martin, Clean Code ch.2")`, `10: ("One name per concept", "Martin, Clean Code ch.2")` (names unchanged); MVP add 9 and 10; HINTs + YAML briefs.

**Step 3:** targeted + full suite PASS. Judgment note for the implementer: Moses' own code uses `m`, `f`, `r` in short scopes — the `live_range_budget` exemption must keep the dogfood score sane; if the dogfood check in Task 10 shows #9 flooding, report rather than silently retune.

**Step 4: Commit** `feat(c09,c10): deterministic naming heuristics`

### Task 6: Projects Stratum — discovery + synthetic triad + history script ✅ COMPLETE (99771c2 + review fixes: tests-only guard, [decision] on triad separation, history smoke test; spec + quality review passed)
**Depends on:** Task 5 (scores embed all six rules)

**Files:**
- Modify: `evals/corpus_score.py` (discovery), `evals/corpus/splits.json` (add `"projects/proj_ledger"` to train), `.gitignore` (add `evals/corpus/projects/moses_*/`)
- Create: `evals/corpus/projects/proj_ledger/problem.md` + three solution dirs (`clean/`, `mid/`, `primitive/`), `evals/build_history_stratum.py`
- Test: `tests/unit/test_corpus_score.py` (extend)

**Step 1: Failing test** (extend `test_corpus_score.py`, following its existing tmp-corpus fixtures): build a tmp corpus containing one flat question and one `projects/`-style question whose solution is a subdirectory of two files; assert both appear in the output keyed `"projects/<qid>"` / solution keyed by directory name, and the directory solution's `loc` covers both files.

**Step 2: Implementation.**

`corpus_score.py` — replace the discovery loop:

```python
def _question_dirs(corpus_root: Path) -> list[tuple[str, Path]]:
    out = []
    for base, prefix in ((corpus_root, ""), (corpus_root / "projects", "projects/")):
        if not base.is_dir():
            continue
        for p in sorted(base.iterdir()):
            if p.is_dir() and (p / "problem.md").exists():
                out.append((f"{prefix}{p.name}", p))
    return out


def _solutions(qdir: Path) -> list[Path]:
    files = sorted(qdir.glob("*.py"))
    dirs = sorted(
        p for p in qdir.iterdir()
        if p.is_dir() and not p.name.startswith((".", "_")) and any(p.rglob("*.py"))
    )
    return files + dirs
```

`run(sol, Config())` already handles both (loader branches on file vs dir); key stays `sol.name`. `problem.md`: "A tiny double-entry ledger library: record transactions, query balances. Three implementations of identical behavior at deliberately different quality." Triad content (author fully in-task; sizes are targets, not straitjackets):

- `clean/` (~90 LOC): `ledger/__init__.py`, `ledger/models.py` (frozen `@dataclass Transaction`, `NewType AccountId`), `ledger/store.py` (one deep class, docstrings, `with`-safe persistence), `tests/test_store.py` (4 asserting tests). Acyclic, hygienic, typed.
- `mid/` (~70 LOC): two modules, partial docstrings, one unused import, dict-based records, 1 lazy test without asserts.
- `primitive/` (~60 LOC): `a.py`/`b.py` importing each other (cycle), module-level `print`, `open()` without `with`, mutable default, no tests, single-char names spanning the file, `get_`/`fetch_` mixed.

No `judgements.json` yet — judging is agentic follow-up; `corpus_report.merge` already tolerates a missing judge entry (`judge.get(fname, {})`).

`build_history_stratum.py`: argparse `--tags` (comma list) + `--out` (default `evals/corpus/projects`); for each tag: `git archive <tag> src/moses | tar -x -C <out>/moses_<tag>/snapshot/` via subprocess, then write `<out>/moses_<tag>/problem.md` ("Moses itself at <tag>; judge holistic code quality"). Follow the evals script shape (`main(argv) -> int`, `raise SystemExit(main())`, run via `-m`). Snapshots land in the gitignored path; judgements, once produced, are checked in beside them.

**Step 3:** extended test red → green; `uv run python -m evals.corpus_score` runs clean over both strata (proj_ledger scored, `moses_*` absent until generated); full suite PASS.

**Step 4: Commit** `feat(evals): projects stratum — directory solutions, synthetic triad, history script`

### Task 7: docs sweep ✅ COMPLETE (e925e6b + footer strip; spec + quality review passed. Follow-up applied: weight/status footers stripped from ALL 31 briefs — commandments.md is the single source of truth for that metadata, killing the drift channel; this also fixed 27/30's wrong "planned" labels)
**Depends on:** Task 6

**Files:**
- Rewrite: `docs/commandments/07-*.md` → `07-code-hygiene.md`, `08-*.md` → `08-dependency-architecture.md`, `26-*.md` → `26-test-health.md` (git mv; content in the established brief format: what it measures, why, violation reasons, how to fix)
- Regenerate: `docs/commandments.md` from live `DESCRIPTIONS`/`WEIGHTS`/`MVP_COMMANDMENTS`/`ALL_COMMANDMENTS` (this also fixes its pre-existing weight and MVP-list drift — write it by hand from the live tables, verify with a throwaway script comparing every row, don't check the script in)
- Modify: `README.md` — rule table (implemented: 1–18, 20–31 minus 19 ⇒ "30 of 31, 29 in MVP"), stale "21 of 31" line, status line; keep structure otherwise
- Modify: `docs/lessons.md` — nothing new (decisions already recorded at design time)

**Verify:** `grep -rn "24 of 31\|21 of 31\|23 in the\|Planned" README.md docs/commandments.md` shows only intended text; every number 1–31 has exactly one row in `docs/commandments.md` whose weight matches `config.WEIGHTS`.

**Added from Task 2 review:** fix stale cross-references in `commandment_prompts.yaml` — entry `"6"`'s `interactions` still says "#26 (validate at boundaries)"; grep the whole YAML for old names of 7/8/26.

**Commit** `docs: v2 briefs for 7/8/26; regenerate commandments.md; README counts`

### Task 8: adversarial pins + graceful-degradation gates ✅ COMPLETE (bbe54cc + threshold comment; spec review passed with worktree break-verification; quality gate closed by coordinator after reviewer infra stalls — groundwork verified)
**Depends on:** Task 7

**Files:**
- Test: `tests/unit/test_adversarial_gaming.py` (append)

Append and make pass (some pass immediately — they are pins; each must be *load-bearing*, verified by temporarily breaking the guard locally, not committed):
- `test_c26_cannot_be_dropped_from_denominator`: codebase with zero tests → status `measured` (the not_measured escape is structurally closed for #26).
- `test_c26_padding_is_a_known_residual`: a padded test file (dozens of `assert True` lines) DOES score high — assert that it does, with a comment documenting the accepted residual (deterministic AST can't judge assertion meaning; the LLM Judge is the backstop, mirroring the C7 aliasing pin). Added per Task 1 quality review.
- `test_c08_cycle_through_relative_imports`: package `p/a.py` (`from .b import f`) + `p/b.py` (`from .a import g`) → cycle detected.
- `test_c07_aliased_dangerous_call_limits`: `from builtins import eval as e; e(x)` and renamed-module forms (`import builtins as b; b.eval(x)`) are NOT caught — assert they are not, with a comment documenting the accepted limit (alias/rename resolution is out of scope; the Judge is the backstop). Direct `builtins.eval(x)` IS caught (closed in Task 2 review).
- `test_c28_cannot_dodge_by_deleting_contracts`: removing the ABC makes #28 `not_measured` — assert exactly that, with a comment: acceptable because C30 charges the deletion (lone/tiny economics) and the measured-set invariant blocks mid-campaign drops.
- **Added from Task 5 review** — `test_c09_rename_to_xx_is_a_known_residual`: renaming a wide-scope `x` to `xx` clears cryptic_name — assert it does, comment the Judge backstop. `test_c10_off_cluster_rename_is_a_known_residual`: `fetch_` → `acquire_` clears mixed_synonyms while staying measured — assert it does, same comment. `test_c10_privatizing_drops_from_population`: `_get`/`_fetch` → not_measured — assert, noting the measured-set invariant is what blocks the mid-campaign flip.

**Commit** `test: adversarial pins for v2 rules`

### Task 9: dead-code cleanup ✅ COMPLETE (1260fbc; verified purely dead — ALL_NUMBERS zero consumers, aug_only never read)
**Depends on:** Task 8

Remove `ALL_NUMBERS` (descriptions.py:53 — research confirmed zero consumers) and C24's never-read `aug_only` accumulation; `grep -rn "ALL_NUMBERS\|aug_only" src tests evals` → zero hits; full suite PASS.

**Commit** `chore: drop dead ALL_NUMBERS and c24 aug_only`

### Task 10: full verification + corpus re-score ✅ COMPLETE (314 passed/1 skipped; dogfood 80.68/A, all six rules measured, no error rows, no flooding; corpus rescored, mean Spearman 0.674 → 0.678 — rank agreement preserved)
**Depends on:** Task 9

- `uv run pytest` → all green (expect ≈ baseline + ~25 new tests).
- Dogfood: `uv run moses judge src/moses --json <scratch>/v3.json --quiet`; inspect per-rule rows: all six new rules `measured` (except #8 if — unexpectedly — one module; it isn't), no `error` rows, #9 not flooding (violations < 30). Compare self-score to the pre-v2 82.86 and report the delta with per-rule attribution (movement is expected and by design; do not tune to flatter the dogfood).
- Re-score corpus: `uv run python -m evals.corpus_score && uv run python -m evals.corpus_report`; commit regenerated `moses_scores.json`/`comparison.*`; report the mean per-question Spearman delta vs 0.674 in the commit message (rank shifts are legitimate — new rules discriminate; recalibration is the follow-up phase).
- Mark all plan tasks complete in this file.

**Commit** `data(corpus): rescore under Commandments v2`

## Review
- [x] Code review requested — per-task two-stage reviews (Tasks 1–9) + final cross-task review (2026-07-05)
- [x] All feedback addressed — incl. the cross-task C28/C30 oscillation find (annotated lone abstractions exempted, both directions pinned)
- [x] Final verification passed — 316 passed / 1 skipped; dogfood 80.68/A, all six rules measured, no error rows; corpus Spearman 0.674 → 0.678
