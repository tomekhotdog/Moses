# Referee Hardening Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use tomek-superpowers:build to implement this plan task-by-task.

**Goal:** Close the ways the Loop's engine can game the Moses Score (measured-set shrinkage, async/`match` AST blind spots, C5's population bug) and consolidate the rule base class so `weight` has one source of truth.

**Architecture:** Three independent detector fixes (C3/C4, C5, C12/C14); one harness change moving the accept decision into `check_invariants.py` as an `accept` subcommand enforcing `measured_after ⊇ measured_before`; one sweep making all 24 rules subclass a corrected `base.Commandment` while the engine stamps the authoritative Weight onto every `CommandmentResult`.

**Tech Stack:** Python 3.12 (so `ast.Match`/`ast.TryStar` need no guards), pytest, bash (ralph.sh).

**Design:** resolved in conversation (2026-07-03 critique session); no separate design doc.

**Verify everything with:** `uv run pytest -q` (baseline before this plan: 214 passed, 1 skipped). Run uv with sandbox disabled (see docs/lessons.md).

---

### Task 1: C3/C4 — async delegation unwrap ✅ COMPLETE (10143af; spec + quality review passed)
**Depends on:** none

**Files:**
- Modify: `src/moses/commandments/c03_pass_through.py` (in `_is_pass_through`, after `call` is extracted at line ~35)
- Modify: `src/moses/commandments/c04_layers.py` (in `_forwards_to`, after `call = stmt.value ...` at line ~67)
- Test: `tests/unit/test_adversarial_gaming.py` (create; shared by Tasks 1–4)

**Step 1: Failing tests.** Add to the new test file (use the existing pattern from `tests/unit/test_cheap_commandments.py`: build a `Codebase` from an inline snippet via `moses.loader`-style construction or a tmp_path fixture — follow how `tests/unit/test_rule_params.py` builds codebases from snippets):

```python
"""Adversarial regression tests: disguises that must NOT evade the referee."""

ASYNC_PASS_THROUGH = '''
class Facade:
    def __init__(self, inner):
        self._inner = inner

    async def fetch(self, key):
        return await self._inner.fetch(key)
'''

def test_c03_counts_async_pass_through(codebase_from_snippet):
    cb = codebase_from_snippet(ASYNC_PASS_THROUGH)
    result = PassThrough().evaluate(cb, C3Config())
    assert result.detail["pass_through"] == 1

ASYNC_WRAPPER = '''
class Wrapper:
    def __init__(self, store):
        self._store = store

    async def get(self, k):
        return await self._store.get(k)

    async def put(self, k, v):
        return await self._store.put(k, v)

    async def delete(self, k):
        return await self._store.delete(k)
'''

def test_c04_counts_async_delegation_wrapper(codebase_from_snippet):
    cb = codebase_from_snippet(ASYNC_WRAPPER)
    result = Layers().evaluate(cb, C4Config())
    assert result.detail["wrappers"] == 1
```

Provide `codebase_from_snippet` as a local fixture (tmp_path → write `mod.py` → `load_codebase`). Import rule classes and their `RuleConfig`s with aliases as above.

**Step 2:** `uv run pytest tests/unit/test_adversarial_gaming.py -q` → FAIL (both).

**Step 3: Implementation.** In both files, immediately after `call` is extracted from the Return/Expr and before the `isinstance(call, ast.Call)` check:

```python
if isinstance(call, ast.Await):
    call = call.value
```

**Step 4:** re-run → PASS. Also `uv run pytest tests/unit/test_cheap_commandments.py tests/unit/test_c04_layers.py -q` → PASS (no regressions).

**Step 5: Commit** `fix(rules): async delegation no longer invisible to C3/C4`

### Task 2: C5 — population via iter_functions ✅ COMPLETE (8f6f70c; spec + quality review passed)
**Depends on:** none (parallel with Task 1)

**Files:**
- Modify: `src/moses/commandments/c05_pull_complexity_down.py`
- Test: `tests/unit/test_adversarial_gaming.py`

**Step 1: Failing test.**

```python
CLASSES_ONLY = '''
class Service:
    def handle(self, request, context, options, flags):
        return request
'''

def test_c05_measures_methods_not_just_top_level_functions(codebase_from_snippet):
    cb = codebase_from_snippet(CLASSES_ONLY)
    result = PullComplexityDown().evaluate(cb, C5Config())
    assert result.status == "measured"          # was not_measured before the fix
    assert result.detail["function_count"] == 1
```

**Step 2:** run → FAIL (`status == "not_measured"`).

**Step 3: Implementation.** Replace the `tree.body` scan (lines 39–57) with the `iter_functions` pattern used by C13 (`c13_few_parameters.py:39`):

```python
for f in iter_functions(codebase):
    if is_private(f.name) or is_dunder(f.name):
        continue
    n = required_param_count(f.node, skip_self=True)
    counts.append(n)
    if n >= 3:
        violations.append(
            {
                "file": f.file.relpath,
                "line": f.lineno,
                "function": f.qualname or f.name,
                "required_params": n,
            }
        )
```

Update imports (`iter_functions`, `is_dunder`; drop `parse_file`, `ast` if now unused) and the module docstring ("per public function (including methods)"). `n >= 3` stays a literal for now (pre-existing; not this plan's scope).

**Step 4:** run new test + `uv run pytest tests/unit -q` → PASS. Note: fixture-based scores for C5 may shift (methods now counted); if `test_cheap_commandments.py`/`test_heavier_commandments.py` assertions fail, they are directional (`bad <= good`) — verify direction still holds and adjust only if an assertion encoded the old population semantics.

**Step 5: Commit** `fix(c05): measure methods via iter_functions, not just module-level defs`

### Task 3: C12/C14 — match / except* complexity ✅ COMPLETE (478b280 + doc fixes; spec + quality review passed)
**Depends on:** none (parallel with Tasks 1–2)

**Files:**
- Modify: `src/moses/commandments/c12_cognitive_complexity.py`
- Modify: `src/moses/commandments/c14_shallow_nesting.py`
- Test: `tests/unit/test_adversarial_gaming.py`

**Step 1: Failing tests.**

```python
MATCH_HEAVY = '''
def dispatch(cmd):
    match cmd:
        case "a":
            return 1
        case "b":
            return 2
        case _:
            return 0
'''

def test_c12_match_adds_cognitive_complexity(codebase_from_snippet):
    cb = codebase_from_snippet(MATCH_HEAVY)
    tree = ast.parse(MATCH_HEAVY)
    fn = tree.body[0]
    assert cognitive_complexity(fn) >= 1     # was 0 before the fix

def test_c14_match_adds_nesting_depth():
    fn = ast.parse(MATCH_HEAVY).body[0]
    assert _max_depth(fn) >= 1               # was 0 before the fix

EXCEPT_STAR = '''
def risky():
    try:
        pass
    except* ValueError:
        pass
'''

def test_c12_except_star_adds_complexity():
    fn = ast.parse(EXCEPT_STAR).body[0]
    assert cognitive_complexity(fn) >= 1

def test_c14_except_star_adds_nesting_depth():
    fn = ast.parse(EXCEPT_STAR).body[0]
    assert _max_depth(fn) >= 1
```

(Import `cognitive_complexity` from c12 and `_max_depth` from c14 directly — they are module-level functions.)

**Step 2:** run → expect FAIL for the two `match` tests and the c14 `except*` test. The c12 `except*` test may already PASS (`visit_ExceptHandler` fires for `TryStar` handlers via `generic_visit`) — if so, keep it as a pin, note it in the commit message.

**Step 3: Implementation.**
- c12: add `visit_Match = _structural` alongside the other structural visitors. Delete the unused `_NESTING_STATEMENTS` tuple **after confirming with grep it has no references** (`grep -rn _NESTING_STATEMENTS src tests`); it is misleading dead code in exactly the area being changed.
- c14: add `ast.Match` and `ast.TryStar` to `_NESTING`. Update both module docstrings' construct lists.

**Step 4:** run → PASS. Full unit suite → PASS.

**Step 5: Commit** `fix(c12,c14): match and except* now count toward complexity and nesting`

### Task 4: Harness measured-set invariant + `accept` subcommand ✅ COMPLETE (76f83ea + 86f8ad3; spec + quality review passed incl. re-review)
**Depends on:** none (parallel with Tasks 1–3)

**Files:**
- Modify: `src/moses/loop_template/check_invariants.py`
- Modify: `src/moses/loop_template/ralph.sh`
- Modify: `src/moses/loop_runner.py` (`_validate_campaign`)
- Modify: `docs/spec.md` (loop acceptance criteria), `docs/lessons.md` (`[decision]` entry)
- Test: `tests/unit/test_check_invariants_accept.py` (create)

**Step 1: Failing tests.** `check_invariants.py` is importable as `moses.loop_template.check_invariants` (real package). Test the accept decision as a function:

```python
def _verdict(score, viol_by_rule):
    return {
        "score": score,
        "commandments": [
            {"number": n, "status": "measured", "violations": [{}] * v}
            for n, v in viol_by_rule.items()
        ],
    }

def test_accept_ok_when_improved(tmp_path):
    before = _verdict(50.0, {3: 2, 5: 1})
    after = _verdict(55.0, {3: 1, 5: 1})
    assert accept_decision(before, after) == (True, "")

def test_reject_when_measured_set_shrinks(tmp_path):
    before = _verdict(50.0, {3: 2, 5: 1})
    after = _verdict(60.0, {3: 1})          # rule 5 vanished; score "improved"
    ok, reason = accept_decision(before, after)
    assert not ok
    assert "5" in reason

def test_reject_on_score_drop():
    ok, _ = accept_decision(_verdict(50.0, {3: 0}), _verdict(49.0, {3: 0}))
    assert not ok

def test_reject_on_violation_rise():
    ok, _ = accept_decision(_verdict(50.0, {3: 0}), _verdict(50.0, {3: 2}))
    assert not ok

def test_validate_flags_shrinking_measured_rules():
    campaign = {
        "schema_version": 1,
        "baseline": {"score": 50.0},
        "iterations": [
            {"iteration": 1, "commit": "x", "score_before": 50.0,
             "score_after": 55.0, "measured_rules": [3, 5]},
            {"iteration": 2, "commit": "y", "score_before": 55.0,
             "score_after": 60.0, "measured_rules": [3]},
        ],
    }
    problems = [p for p in _problems(campaign, repo) if "measured" in p]
    assert problems  # iteration 2 shrank the measured set
```

(For `_problems`, stub `_commit_exists` or point `repo` at a tmp git repo — follow whatever existing harness tests do in `tests/integration/test_loop_harness.py`. Skip commit-existence noise by filtering problem strings as shown.)

**Step 2:** run → FAIL (functions don't exist).

**Step 3: Implementation.**

In `check_invariants.py`:

```python
def measured_rules_of(verdict: dict) -> list[int]:
    return sorted(
        c["number"] for c in verdict.get("commandments", [])
        if c.get("status") == "measured"
    )


def measured_violations_of(verdict: dict) -> int:
    return sum(
        len(c.get("violations", []))
        for c in verdict.get("commandments", [])
        if c.get("status") == "measured"
    )


def accept_decision(before: dict, after: dict) -> tuple[bool, str]:
    """The Iteration acceptance rule. All three must hold:
    score must not drop, violations must not rise, and the set of measured
    Commandments must not shrink (dropping a rule from the denominator is the
    cheapest way to fake an improvement)."""
    if float(after["score"]) < float(before["score"]):
        return False, f"score dropped {before['score']} -> {after['score']}"
    vb, va = measured_violations_of(before), measured_violations_of(after)
    if va > vb:
        return False, f"violations rose {vb} -> {va}"
    missing = set(measured_rules_of(before)) - set(measured_rules_of(after))
    if missing:
        return False, f"measured set shrank: lost rules {sorted(missing)}"
    return True, ""


def cmd_accept(args: argparse.Namespace) -> int:
    before = _load(Path(args.before))
    after = _load(Path(args.after))
    ok, reason = accept_decision(before, after)
    if not ok:
        print(f"REJECT: {reason}", file=sys.stderr)
        return 1
    print("ACCEPT")
    return 0
```

Wire the subparser (`accept`, `--before`, `--after`). In `cmd_record`: add optional `--measured-after` (comma-separated ints); when present, store `record["measured_rules"] = [int(x) for x in args.measured_after.split(",") if x]`. In `_problems`: track `prev_measured` (from each iteration that has `measured_rules`; baseline may not have it — tolerate absence for old campaigns) and yield when an iteration's set is not a superset of the previous known set.

In `ralph.sh` step 4, replace the inline `python3 -c "... float('${after_score}') ..."` acceptance check (line 184) with:

```bash
if python3 "${CHECKER}" accept --before "${VERDICT}" --after "${AFTER}" >>"${LOG}" 2>&1; then
```

(This also removes the shell-into-Python string splicing.) Add a helper `measured_of() { python3 -c 'import json,sys; print(",".join(str(c["number"]) for c in json.load(open(sys.argv[1]))["commandments"] if c.get("status")=="measured"))' "$1"; }` and pass `--measured-after "$(measured_of "${AFTER}")"` to the `record` call.

In `loop_runner._validate_campaign`: mirror the superset check (same tolerant semantics) so `moses loop check` audits it. Keep the mirror textually close to `check_invariants._problems`' version.

Docs: in `spec.md`'s loop section, extend the acceptance sentence to "...reverts any change that regresses the Score, increases violations, **or shrinks the set of measured Commandments**". In `lessons.md` add under "The loop": `[decision] Iteration acceptance requires measured_after ⊇ measured_before — a rule dropping out of the denominator is the cheapest fake improvement; enforced in check_invariants.py accept, not in the rules.`

**Step 4:** `uv run pytest tests/unit/test_check_invariants_accept.py tests/integration -q` → PASS.

**Step 5: Commit** `feat(loop): accept subcommand enforces measured-set invariant`

### Task 5: base.Commandment consolidation + engine weight stamping ✅ COMPLETE (cee0598 + __init_subclass__ contract enforcement; spec + quality review passed)
**Depends on:** Tasks 1–3 (touches the same rule files; run after they land)

**Files:**
- Modify: `src/moses/models.py`, `src/moses/commandments/base.py`, `src/moses/engine.py`, all 24 `src/moses/commandments/c*.py`
- Test: `tests/unit/test_commandment_base.py` (create)

**Step 1: Failing tests.**

```python
def test_all_rules_subclass_commandment():
    from moses.commandments import ALL_COMMANDMENTS
    from moses.commandments.base import Commandment
    assert all(isinstance(c, Commandment) for c in ALL_COMMANDMENTS)

def test_no_rule_declares_its_own_weight():
    import inspect
    from moses.commandments import ALL_COMMANDMENTS
    for c in ALL_COMMANDMENTS:
        assert "weight" not in vars(type(c)), type(c).__name__

def test_verdict_weight_column_reflects_overridden_weight(tmp_path, bad_codebase_root):
    # the display bug: W column must show the weight scoring actually used
    from moses import engine
    from moses.config import Config
    cfg = Config()
    cfg = ...  # override rule 3's weight via cfg.commandments.with_weight(3, 9)
    verdict = engine.run(bad_codebase_root, cfg)
    r3 = next(c for c in verdict.commandments if c.number == 3)
    assert r3.weight == 9
```

(Check `CommandmentsConfig`'s actual override API in `config.py` — `with_weight` exists per the earlier analysis; adapt to its real signature. `bad_codebase_root` = `tests/fixtures/bad_example`.)

**Step 2:** run → FAIL.

**Step 3: Implementation.**

`base.py` (full replacement of the class; the module keeps `not_measured`):

```python
"""Base class and helpers shared across Commandment implementations."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import ClassVar

from ..models import CommandmentResult


class Commandment(ABC):
    """Every rule subclasses this. Set ``number``, ``name``, ``RuleConfig``;
    implement ``evaluate``. The engine threads the rule's RuleConfig in and
    stamps the authoritative Weight onto the result afterwards — rules never
    know their own weight."""

    number: ClassVar[int]
    name: ClassVar[str]
    RuleConfig: ClassVar[type]

    @abstractmethod
    def evaluate(self, codebase, config) -> CommandmentResult: ...

    def not_measured(self) -> CommandmentResult:
        """Early-exit result when the rule's population is empty."""
        return CommandmentResult(number=self.number, name=self.name)


def not_measured(number: int, name: str) -> CommandmentResult:
    """Placeholder for an unimplemented or disabled Commandment."""
    return CommandmentResult(number=number, name=name)
```

`models.py`: change `weight: int` to `weight: int = 0` and the comment to `# Display value; stamped by the engine from CommandmentsConfig.weight_for — rules never set it.` **Field order note:** `weight` currently precedes `metric` (which has a default), so giving it a default is safe.

`engine.py` in `run()`: after every branch that produces a `result` (rule result, error result, not_measured placeholders), stamp before appending:

```python
result.weight = config.commandments.weight_for(number)
results.append(result)
```

Restructure so there is exactly one stamp+append point at the loop bottom (the disabled/unimplemented branches currently `continue` after appending — convert them to assign `result = not_measured(number, name)` and fall through). Remove `weight=config.commandments.weight_for(number)` from the error-branch constructor (now redundant).

Each of the 24 rule modules:
1. `from .base import Commandment` (adjust: `from ._ast_helpers import ...` stays; base import is `from .base import Commandment`).
2. `class X(Commandment):`
3. Delete the `@property def weight` block and its local `WEIGHTS` import.
4. Replace `return CommandmentResult(NUMBER, NAME, self.weight, status="not_measured")` with `return self.not_measured()`.
5. Delete `weight=self.weight,` from the measured-path constructor.

After the sweep, verify with: `grep -rn "def weight" src/moses/commandments/` → only zero hits expected; `grep -rn "self.weight" src/moses/commandments/` → zero hits.

**Step 4:** `uv run pytest -q` → full suite PASS. The JSON schema is unchanged (`weight` still serialized, now always the authoritative value).

**Step 5: Commit** `refactor(rules): true Commandment ABC; engine stamps authoritative weight`

### Task 6: Full verification ✅ COMPLETE (241 passed/1 skipped; dogfood judge clean, no error rules; corpus rescored d882622 — 40/129 shifted, mean +0.64, mean Spearman unchanged at 0.674)
**Depends on:** Tasks 1–5

- `uv run pytest -q` → all pass, no new skips.
- `uv run moses judge src/moses --quiet --json /tmp/v.json` (scratchpad) → runs clean; spot-check that C5's `detail.function_count` is now much larger than the old top-level-only count and no rule reports `status: "error"`.
- `uv run python -m evals.corpus_score` — **do not run the optimizer**; just confirm corpus scoring still executes. Scores will shift (C5/C12/C14 semantics changed); note in the commit message that recalibration is a known follow-up, per docs/spec.md Phase 2.
- Mark plan tasks complete in this file.

## Review
- [ ] Code review requested
- [ ] All feedback addressed
- [ ] Final verification passed
