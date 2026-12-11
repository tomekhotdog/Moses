# Score v3 Foundation Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use tomek-superpowers:build to implement this plan task-by-task.

**Goal:** Cut one thin, complete path through Score v3 — Loop safety fixes, the Violation and Tablet model, the Complexity Tablet end to end, a seed Benchmark, and the first ValiditySuite checks — without changing the v2 Score.
**Architecture:** Strangler migration. Each Commandment gains a `detect()` that returns located Violations; `tablets.py` turns them into FlaggedShare per Tablet and `normalisation.py` into a score. The result rides on the Verdict under a `v3` key beside the untouched v2 Score until every Tablet is migrated and a later plan flips the Score.
**Tech Stack:** Python 3.12, stdlib `ast`, radon (v2 path only), pytest, click, rich.
**Design:** `docs/plans/2026-12-11-score-v3-tablets-design.md`

**Running tests on this machine.** Use `.venv/bin/python -m pytest …` from the repository root. Do not use `uv run moses`: the venv's `.pth` files are hidden by macOS and the console script cannot import (see `docs/lessons.md`, "A venv under `~/Documents`"). Task 1 makes the suite independent of that.

**This is plan 1 of 5.** The roadmap at the end lists the rest; each is written when its inputs exist.

---

### Task 1: The Loop runs under Moses' own interpreter ✅ `301d166`, `26771ef`
**Depends on:** none

**Files:**
- Create: `src/moses/__main__.py`
- Modify: `src/moses/loop_runner.py` (`_loop_env`, imports)
- Modify: `src/moses/loop_template/ralph.sh`
- Modify: `tests/conftest.py`
- Test: `tests/integration/test_loop_harness.py`

**Why:** `loop_runner.py:235` falls back to `sys.executable` when `moses` is not on `PATH`, and `ralph.sh` then runs `python judge …`. `ralph.sh` also runs its checker under whatever `python3` is first on `PATH`.

**Step 1: Write the failing test** — append to `tests/integration/test_loop_harness.py`:
```python
def test_harness_runs_without_moses_on_path(inited_repo, monkeypatch):
    # A work laptop may have neither `moses` nor a suitable `python3` on PATH.
    # The harness must judge with the interpreter that is running Moses.
    monkeypatch.setenv("PATH", "/usr/bin:/bin")
    code = loop_run(
        worktree=inited_repo, engine="none",
        max_iterations=1, max_hours=0.0, cooldown=0,
    )
    log = (inited_repo / ".moses" / "loop.log").read_text(encoding="utf-8")
    assert "judge produced no verdict" not in log, log
    assert code == 0, log
```

**Step 2: Run test to verify it fails**
Run: `.venv/bin/python -m pytest tests/integration/test_loop_harness.py::test_harness_runs_without_moses_on_path -q`
Expected: FAIL — log contains `judge produced no verdict`.

**Step 3: Write minimal implementation**

`src/moses/__main__.py`:
```python
"""``python -m moses`` — the CLI under whichever interpreter is asked."""

from .cli import main

if __name__ == "__main__":
    main()
```

`tests/conftest.py` — add `import os` to the imports and append:
```python
SRC = Path(__file__).parent.parent / "src"


@pytest.fixture(autouse=True, scope="session")
def _subprocesses_import_the_working_tree():
    """Subprocesses spawned by tests (the harness, ``python -m moses``) must
    import the same source tree the in-process tests do, whatever is or is not
    installed in the environment."""
    previous = os.environ.get("PYTHONPATH")
    os.environ["PYTHONPATH"] = str(SRC) + (os.pathsep + previous if previous else "")
    yield
    if previous is None:
        os.environ.pop("PYTHONPATH", None)
    else:
        os.environ["PYTHONPATH"] = previous
```

`src/moses/loop_runner.py` — delete `import shutil` and replace the body of `_loop_env`:
```python
    env = dict(os.environ)
    # The coding engine is told to run `moses …`; make the console script that
    # sits beside this interpreter resolvable even when PATH lacks it.
    env["PATH"] = str(Path(sys.executable).parent) + os.pathsep + env.get("PATH", "")
    env.update(
        {
            "MOSES_WORKTREE": str(paths.worktree),
            "MOSES_STATE_DIR": str(paths.state_dir),
            "MOSES_ENGINE": engine,
            "MOSES_MAX_ITERATIONS": str(max_iterations),
            "MOSES_MAX_HOURS": str(max_hours),
            "MOSES_COOLDOWN": str(cooldown),
            "MOSES_PYTHON": sys.executable,
        }
    )
    return env
```

`src/moses/loop_template/ralph.sh`:
- In the header comment, replace the `MOSES_BIN` line with
  `#   MOSES_PYTHON          interpreter that runs Moses and the checker`.
- Replace `MOSES_BIN="${MOSES_BIN:-moses}"` with `MOSES_PYTHON="${MOSES_PYTHON:-python3}"`.
- In `judge_into`, replace `"${MOSES_BIN}" judge` with `"${MOSES_PYTHON}" -m moses judge`.
- Replace every other invocation of `python3` with `"${MOSES_PYTHON}"`.

Check: `grep -n "python3\|MOSES_BIN" src/moses/loop_template/ralph.sh` prints only the `MOSES_PYTHON="${MOSES_PYTHON:-python3}"` line. `grep -rn "MOSES_BIN" src tests` prints nothing.

**Step 4: Run tests to verify they pass**
Run: `.venv/bin/python -m pytest tests/integration -q`
Expected: PASS, including when run without `PYTHONPATH` or the venv `bin/` exported in the shell.

**Step 5: Commit**
```bash
git add src/moses/__main__.py src/moses/loop_runner.py src/moses/loop_template/ralph.sh tests/conftest.py tests/integration/test_loop_harness.py
git commit -m "fix(loop): run the harness under Moses' own interpreter"
```

### Task 2: The Loop hides its state directory from git ✅ `d9e51bb` + follow-ups (entry anchored at the repository root, glob characters escaped, exclude before copy, OSError → LoopError)
**Depends on:** Task 1

**Files:**
- Modify: `src/moses/loop_runner.py` (`loop_init`, new `_exclude_state_dir`)
- Test: `tests/integration/test_loop_harness.py`

**Why:** `ralph.sh` runs `git clean -fd` on a rejected Iteration and `git add -A` on an accepted one. Without an ignore rule the first deletes `campaign.json` and the second commits it. The test fixture hides this with its own `.gitignore`.

**Step 1: Write the failing test** — in `tests/integration/test_loop_harness.py`, delete the fixture's `.gitignore` line and the comment block above it, then append:
```python
def test_state_dir_is_invisible_to_git(inited_repo):
    # The harness runs `git clean -fd` on reject and `git add -A` on accept:
    # the campaign ledger must survive the first and never enter the second.
    assert _git_out(["status", "--porcelain"], inited_repo) == ""
    assert (inited_repo / ".moses" / "campaign.json").exists()
```

**Step 2: Run tests to verify they fail**
Run: `.venv/bin/python -m pytest tests/integration/test_loop_harness.py -q`
Expected: FAIL — `test_state_dir_is_invisible_to_git` sees `?? .moses/`; the reject-path test cannot read `campaign.json`.

**Step 3: Write minimal implementation** — in `src/moses/loop_runner.py`, add below `_copy_template`:
```python
def _exclude_state_dir(worktree: Path, state_dir_name: str) -> None:
    """Hide the state dir from git, so the harness's own ``git clean -fd`` and
    ``git add -A`` can neither delete nor commit the campaign ledger."""
    exclude = Path(_git_ok(["rev-parse", "--git-path", "info/exclude"], worktree))
    if not exclude.is_absolute():
        exclude = worktree / exclude
    entry = f"/{state_dir_name}/"
    existing = exclude.read_text(encoding="utf-8") if exclude.exists() else ""
    if entry in existing.splitlines():
        return
    exclude.parent.mkdir(parents=True, exist_ok=True)
    separator = "" if not existing or existing.endswith("\n") else "\n"
    exclude.write_text(f"{existing}{separator}{entry}\n", encoding="utf-8")
```
and in `loop_init`, directly after `_copy_template(state_dir)`:
```python
    _exclude_state_dir(worktree, state_dir_name)
```

**Step 4: Run tests to verify they pass**
Run: `.venv/bin/python -m pytest tests/integration -q`
Expected: PASS

**Step 5: Commit**
```bash
git add src/moses/loop_runner.py tests/integration/test_loop_harness.py
git commit -m "fix(loop): exclude the state dir from git at init"
```

### Task 3: `--in-place` refuses a dirty tree ✅ `27cac94` + follow-up (the `loop` CLI group reports a LoopError in one line)
**Depends on:** Task 2

**Files:**
- Modify: `src/moses/loop_runner.py` (`loop_init`)
- Modify: `README.md` (Loop section)
- Test: `tests/integration/test_loop.py`

**Step 1: Write the failing test** — append to `tests/integration/test_loop.py` (add `LoopError` to the `moses.loop_runner` import):
```python
def test_in_place_refuses_a_dirty_tree(temp_repo):
    # A rejected Iteration runs `git reset --hard` and `git clean -fd`; on a
    # dirty tree that would destroy the developer's uncommitted work.
    (temp_repo / "wip.py").write_text("x = 1\n", encoding="utf-8")
    with pytest.raises(LoopError, match="clean working tree"):
        loop_init(target=temp_repo, in_place=True, target_path="src/")
    assert not (temp_repo / ".moses").exists()
```

**Step 2: Run test to verify it fails**
Run: `.venv/bin/python -m pytest tests/integration/test_loop.py::test_in_place_refuses_a_dirty_tree -q`
Expected: FAIL — `DID NOT RAISE`.

**Step 3: Write minimal implementation** — in `loop_init`, replace
```python
    if in_place:
        worktree = target
```
with
```python
    if in_place:
        if _git_ok(["status", "--porcelain"], target):
            raise LoopError(
                "--in-place needs a clean working tree: a rejected iteration runs "
                "`git reset --hard` and `git clean -fd`. Commit or stash first."
            )
        worktree = target
```
In `README.md`, add as the first paragraph under "## The Autonomous Loop (RALPH)":
```markdown
> **Experimental on repositories other than Moses.** The Loop accepts a change
> on Score and Violation count alone; it does not run the project's tests.
```

**Step 4: Run tests to verify they pass**
Run: `.venv/bin/python -m pytest tests -q`
Expected: PASS (317 or more passed, 1 skipped). If another test calls `loop_init(in_place=True)` on a dirty tree, commit its fixture's changes first.

**Step 5: Commit**
```bash
git add src/moses/loop_runner.py README.md tests/integration/test_loop.py
git commit -m "fix(loop): refuse --in-place on a dirty working tree"
```

### Task 4: Violation and Fingerprint ✅ `ae30e64`, `68562e1`
**Depends on:** none (can run parallel with Tasks 1–3)

**Files:**
- Modify: `src/moses/models.py`
- Test: `tests/unit/test_violations.py`

**Step 1: Write the failing test** — `tests/unit/test_violations.py`:
```python
"""A Fingerprint identifies a Violation across runs, so that a later ratchet or
Loop can tell a new Violation from one that merely moved."""

from __future__ import annotations

import random

from moses.models import Violation, fingerprinted


def _v(line, end=None, *, symbol="f", reason="over_length", commandment=11, file="a.py"):
    return Violation(
        commandment=commandment, reason=reason, file=file,
        line=line, end_line=end or line, symbol=symbol,
    )


def test_fingerprint_survives_a_line_shift():
    before = fingerprinted([_v(10, 40), _v(50, 90, symbol="g")])
    after = fingerprinted([_v(13, 43), _v(53, 93, symbol="g")])
    assert [v.fingerprint for v in before] == [v.fingerprint for v in after]


def test_violations_sharing_a_key_get_distinct_fingerprints():
    first, second = fingerprinted([_v(10, reason="magic"), _v(12, reason="magic")])
    assert first.fingerprint and second.fingerprint
    assert first.fingerprint != second.fingerprint


def test_fingerprint_depends_on_every_key_part():
    base = fingerprinted([_v(10)])[0].fingerprint
    for other in (_v(10, symbol="g"), _v(10, reason="x"), _v(10, commandment=12), _v(10, file="b.py")):
        assert fingerprinted([other])[0].fingerprint != base


def test_fingerprints_do_not_depend_on_input_order():
    violations = [_v(line, reason="magic") for line in (5, 9, 30)] + [_v(7, symbol="g")]
    expected = {(v.symbol, v.line): v.fingerprint for v in fingerprinted(violations)}
    shuffled = violations[:]
    random.Random(7).shuffle(shuffled)
    assert {(v.symbol, v.line): v.fingerprint for v in fingerprinted(shuffled)} == expected


def test_to_dict_round_trips_the_span():
    v = fingerprinted([_v(10, 40)])[0]
    assert v.to_dict() == {
        "commandment": 11, "reason": "over_length", "file": "a.py",
        "line": 10, "end_line": 40, "symbol": "f", "detail": {},
        "fingerprint": v.fingerprint, "suppressed": False,
    }
```

**Step 2: Run test to verify it fails**
Run: `.venv/bin/python -m pytest tests/unit/test_violations.py -q`
Expected: FAIL — `ImportError: cannot import name 'Violation'`.

**Step 3: Write minimal implementation** — in `src/moses/models.py`, extend the imports to
```python
import hashlib
from collections import Counter
from dataclasses import dataclass, field, replace
from pathlib import Path
```
update the module docstring's term list to add `Violation, Span, Fingerprint`, and add after `Codebase`:
```python
@dataclass(frozen=True)
class Violation:
    """One located breach of a Commandment. ``line``..``end_line`` is its Span:
    the unit the detector judged (a line, a function, a class, a module)."""

    commandment: int
    reason: str
    file: str
    line: int
    end_line: int
    symbol: str = ""
    detail: dict = field(default_factory=dict, compare=False)
    fingerprint: str = ""
    suppressed: bool = False

    def to_dict(self) -> dict:
        return {
            "commandment": self.commandment,
            "reason": self.reason,
            "file": self.file,
            "line": self.line,
            "end_line": self.end_line,
            "symbol": self.symbol,
            "detail": self.detail,
            "fingerprint": self.fingerprint,
            "suppressed": self.suppressed,
        }


def fingerprinted(violations: list[Violation]) -> list[Violation]:
    """Stamp each Violation with a Fingerprint that survives line shifts: the
    hash of (Commandment, reason, file, symbol) and the Violation's ordinal
    among those sharing that key, in line order."""
    seen: Counter = Counter()
    stamped = []
    for v in sorted(violations, key=lambda v: (v.file, v.line, v.end_line, v.commandment, v.reason)):
        key = (v.commandment, v.reason, v.file, v.symbol)
        ordinal = seen[key]
        seen[key] += 1
        digest = hashlib.sha1("\x1f".join(map(str, (*key, ordinal))).encode("utf-8")).hexdigest()
        stamped.append(replace(v, fingerprint=digest[:16]))
    return stamped
```

**Step 4: Run test to verify it passes**
Run: `.venv/bin/python -m pytest tests/unit/test_violations.py -q`
Expected: PASS (5 passed)

**Step 5: Commit**
```bash
git add src/moses/models.py tests/unit/test_violations.py
git commit -m "feat(models): Violation with a line-shift-stable Fingerprint"
```

### Task 5: FlaggedShare and the Tablet registry ✅ `9d3b653` + follow-ups (`Unit` renamed `FunctionMass`; lines numbered as the parser does; Span validated)
**Depends on:** Task 4

**Files:**
- Create: `src/moses/tablets.py`
- Modify: `src/moses/models.py` (`SourceFile.non_blank_lines`, `Codebase.without_tests`, `FunctionMass`)
- Modify: `tests/conftest.py` (`make_codebase`)
- Test: `tests/unit/test_flagged_share.py`

**Step 1: Write the failing test**

`tests/conftest.py` — add `import textwrap`, extend the models import to `from moses.models import Codebase, SourceFile`, and append:
```python
@pytest.fixture
def make_codebase(tmp_path):
    """Build a Codebase from ``{relpath: source}``; sources are dedented."""

    def _make(files: dict[str, str]) -> Codebase:
        sources = []
        for relpath, text in files.items():
            body = textwrap.dedent(text).lstrip("\n")
            path = tmp_path / relpath
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(body, encoding="utf-8")
            sources.append(SourceFile(path=path, relpath=relpath, text=body))
        return Codebase(root=tmp_path, files=sources)

    return _make
```

`tests/unit/test_flagged_share.py`:
```python
"""FlaggedShare charges each line once, however many Commandments flag it —
the property that stops one defect being billed four times."""

from __future__ import annotations

from moses.models import FunctionMass, Violation
from moses.tablets import TABLETS, line_share, mass_share, tablet_of

TEN_LINES = "".join(f"x{i} = {i}\n" for i in range(10))


def _v(line, end, *, commandment=11, file="a.py", suppressed=False):
    return Violation(
        commandment=commandment, reason="r", file=file,
        line=line, end_line=end, suppressed=suppressed,
    )


def test_overlapping_spans_are_charged_once(make_codebase):
    files = make_codebase({"a.py": TEN_LINES}).files
    share = line_share([_v(1, 4), _v(3, 6, commandment=12)], files)
    assert share == 0.6


def test_blank_lines_inside_a_span_are_not_counted(make_codebase):
    files = make_codebase({"a.py": "a = 1\n\n\nb = 2\nc = 3\nd = 4\n"}).files
    assert line_share([_v(1, 4)], files) == 0.5  # lines 1 and 4 of 4 non-blank


def test_suppressed_violations_do_not_flag(make_codebase):
    files = make_codebase({"a.py": TEN_LINES}).files
    assert line_share([_v(1, 5, suppressed=True)], files) == 0.0


def test_violations_outside_the_population_are_ignored(make_codebase):
    files = make_codebase({"a.py": TEN_LINES}).files
    assert line_share([_v(1, 5, file="tests/test_a.py")], files) == 0.0


def test_empty_population_is_not_measured():
    assert line_share([_v(1, 5)], []) is None
    assert mass_share([_v(1, 5)], []) is None


def test_mass_share_weights_units_by_mass():
    units = [FunctionMass(file="a.py", lines=(1,), mass=3.0), FunctionMass(file="a.py", lines=(20,), mass=1.0)]
    assert mass_share([_v(1, 10)], units) == 0.75


def test_a_unit_is_flagged_through_any_of_its_members():
    # A function with a folded helper is one unit with two def lines.
    units = [FunctionMass(file="a.py", lines=(1, 40), mass=2.0), FunctionMass(file="a.py", lines=(60,), mass=2.0)]
    assert mass_share([_v(40, 50)], units) == 0.5


def test_every_commandment_sits_on_exactly_one_tablet():
    numbers = [n for tablet in TABLETS for n in tablet.commandments]
    assert sorted(numbers) == list(range(1, 35))
    assert tablet_of(12).name == "Complexity"
```

**Step 2: Run test to verify it fails**
Run: `.venv/bin/python -m pytest tests/unit/test_flagged_share.py -q`
Expected: FAIL — `ImportError: cannot import name 'FunctionMass'`.

**Step 3: Write minimal implementation**

`src/moses/models.py` — add `from functools import cached_property` to the imports; inside `SourceFile` add:
```python
    @cached_property
    def non_blank_lines(self) -> frozenset[int]:
        """1-based numbers of the lines that are not blank."""
        return frozenset(
            number for number, line in enumerate(self.text.splitlines(), start=1) if line.strip()
        )
```
inside `Codebase` add:
```python
    def without_tests(self) -> "Codebase":
        """The same tree minus test files: the population of every source Tablet."""
        return Codebase(root=self.root, files=[f for f in self.files if not f.is_test])
```
and after `fingerprinted` add:
```python
@dataclass(frozen=True)
class FunctionMass:
    """One weighted member of a by-mass population: a function, together with
    any helpers folded into it. ``lines`` holds the ``def`` line of each member;
    the FunctionMass is flagged when any of them lies inside a Violation's Span."""

    file: str
    lines: tuple[int, ...]
    mass: float
```

`src/moses/tablets.py`:
```python
"""Tablets: groups of Commandments scored once, by FlaggedShare.

A Tablet's metric is the share of its population covered by the union of its
Commandments' unsuppressed Spans, so a line flagged by three Commandments is
charged once.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from typing import Iterable, Sequence

from .models import SourceFile, FunctionMass, Violation


@dataclass(frozen=True)
class Tablet:
    name: str
    commandments: tuple[int, ...]
    by_mass: bool = False  # population is function FunctionMasses weighted by mass, not lines


TABLETS: tuple[Tablet, ...] = (
    Tablet("Complexity", (11, 12, 13, 14, 31), by_mass=True),
    Tablet("Duplication", (3, 4, 16, 17)),
    Tablet("ErrorHandling", (6, 18, 32)),
    Tablet("ModuleDesign", (1, 2, 8, 21, 22, 28, 29, 30)),
    Tablet("Clarity", (5, 9, 10, 15, 23, 24, 25, 27)),
    Tablet("Hygiene", (7, 33, 34)),
    Tablet("Tests", (19, 20, 26)),
)

_TABLET_BY_COMMANDMENT = {n: tablet for tablet in TABLETS for n in tablet.commandments}


def tablet_of(number: int) -> Tablet:
    return _TABLET_BY_COMMANDMENT[number]


def _spans_by_file(violations: Iterable[Violation]) -> dict[str, list[tuple[int, int]]]:
    spans: dict[str, list[tuple[int, int]]] = defaultdict(list)
    for v in violations:
        if not v.suppressed:
            spans[v.file].append((v.line, v.end_line))
    return spans


def line_share(violations: Iterable[Violation], population: Sequence[SourceFile]) -> float | None:
    """Flagged non-blank lines over all non-blank lines of ``population``;
    ``None`` when the population is empty."""
    total = sum(len(f.non_blank_lines) for f in population)
    if total == 0:
        return None
    spans = _spans_by_file(violations)
    flagged = 0
    for f in population:
        covered: set[int] = set()
        for start, end in spans.get(f.relpath, ()):
            covered.update(range(start, end + 1))
        flagged += len(covered & f.non_blank_lines)
    return flagged / total


def mass_share(violations: Iterable[Violation], units: Sequence[FunctionMass]) -> float | None:
    """Mass of flagged FunctionMasses over the mass of all FunctionMasses; ``None`` when there is
    no mass to share."""
    total = sum(u.mass for u in units)
    if total == 0:
        return None
    spans = _spans_by_file(violations)
    flagged = sum(
        u.mass
        for u in units
        if any(start <= line <= end for start, end in spans.get(u.file, ()) for line in u.lines)
    )
    return flagged / total
```

**Step 4: Run test to verify it passes**
Run: `.venv/bin/python -m pytest tests/unit/test_flagged_share.py -q`
Expected: PASS (8 passed)

**Step 5: Commit**
```bash
git add src/moses/tablets.py src/moses/models.py tests/conftest.py tests/unit/test_flagged_share.py
git commit -m "feat(tablets): Tablet registry and FlaggedShare over a union of Spans"
```

### Task 6: Normalisation ✅ `b14b0c5`, `0d285fd`, follow-up (ties take their mid-rank, quantiles sorted, NaN raises — the code below is superseded by the committed module)
**Depends on:** none (can run parallel with Tasks 1–5)

**Files:**
- Create: `src/moses/normalisation.py`
- Test: `tests/unit/test_normalisation.py`

**Step 1: Write the failing test** — `tests/unit/test_normalisation.py`:
```python
"""Normalisation places a FlaggedShare among the Benchmark repositories. Its
shape is what lets a Loop or a ratchet see progress anywhere on the scale."""

from __future__ import annotations

import pytest

from moses.normalisation import score_from_share

# 21 quantiles with ties at both ends, as a real Benchmark produces.
QUANTILES = [0.0, 0.0, 0.0, 0.02, 0.04, 0.05, 0.07, 0.08, 0.10, 0.12, 0.15,
             0.18, 0.20, 0.24, 0.28, 0.33, 0.40, 0.48, 0.55, 0.55, 0.70]


def test_nothing_flagged_is_perfect_and_everything_flagged_is_zero():
    assert score_from_share(0.0, QUANTILES) == 100.0
    assert score_from_share(1.0, QUANTILES) == 0.0


def test_the_median_benchmark_repository_scores_fifty():
    assert score_from_share(QUANTILES[10], QUANTILES) == pytest.approx(50.0)


def test_best_and_worst_benchmark_repositories_leave_headroom():
    quantiles = [0.1, 0.2, 0.3, 0.4, 0.5]
    assert score_from_share(0.1, quantiles) == pytest.approx(95.0)
    assert score_from_share(0.5, quantiles) == pytest.approx(5.0)
    assert 95.0 < score_from_share(0.05, quantiles) < 100.0
    assert 0.0 < score_from_share(0.75, quantiles) < 5.0


def test_score_never_rises_as_more_code_is_flagged():
    grid = [i / 2000 for i in range(2001)]
    scores = [score_from_share(x, QUANTILES) for x in grid]
    assert all(a >= b for a, b in zip(scores, scores[1:]))


def test_no_cliff_at_a_tied_quantile():
    for tied in (0.0, 0.55):
        assert score_from_share(tied + 1e-9, QUANTILES) == pytest.approx(
            score_from_share(tied, QUANTILES), abs=1e-3
        )


def test_without_a_benchmark_the_mapping_is_linear():
    assert score_from_share(0.25) == 75.0


def test_out_of_range_shares_are_clamped():
    assert score_from_share(-0.1, QUANTILES) == 100.0
    assert score_from_share(1.7, QUANTILES) == 0.0
```

**Step 2: Run test to verify it fails**
Run: `.venv/bin/python -m pytest tests/unit/test_normalisation.py -q`
Expected: FAIL — `ModuleNotFoundError: No module named 'moses.normalisation'`.

**Step 3: Write minimal implementation** — `src/moses/normalisation.py`:
```python
"""Normalisation: a FlaggedShare's position among the Benchmark repositories.

One mechanism for every Tablet and Commandment. The best Benchmark repository
maps to 95 and the worst to 5, leaving headroom at both ends; nothing flagged is
100 and everything flagged is 0; the mapping is piecewise linear in between.
"""

from __future__ import annotations

from bisect import bisect_right
from typing import Sequence

BEST = 95.0
WORST = 5.0


def _knots(quantiles: Sequence[float]) -> list[tuple[float, float]]:
    """(share, score) knots, share ascending. Tied quantiles keep their best
    rank so the mapping has no vertical drop; the two anchors always win."""
    points: dict[float, float] = {}
    last = len(quantiles) - 1
    for rank, quantile in enumerate(quantiles):
        share = min(1.0, max(0.0, float(quantile)))
        position = rank / last if last else 0.5
        score = BEST - (BEST - WORST) * position
        points[share] = max(points.get(share, score), score)
    points[0.0] = 100.0
    points[1.0] = 0.0
    return sorted(points.items())


def score_from_share(share: float, quantiles: Sequence[float] = ()) -> float:
    """Map a FlaggedShare in [0, 1] to a score in [0, 100].

    ``quantiles`` are evenly spaced Benchmark quantiles of the same metric,
    ascending. Without them the mapping is linear — the provisional scale used
    before a Benchmark exists for the metric.
    """
    share = min(1.0, max(0.0, share))
    if not quantiles:
        return 100.0 * (1.0 - share)
    knots = _knots(quantiles)
    upper = bisect_right([x for x, _ in knots], share)
    if upper == len(knots):
        return 0.0
    (x0, y0), (x1, y1) = knots[upper - 1], knots[upper]
    return y0 + (y1 - y0) * (share - x0) / (x1 - x0)
```

**Step 4: Run test to verify it passes**
Run: `.venv/bin/python -m pytest tests/unit/test_normalisation.py -q`
Expected: PASS (7 passed)

**Step 5: Commit**
```bash
git add src/moses/normalisation.py tests/unit/test_normalisation.py
git commit -m "feat(normalisation): FlaggedShare to score via Benchmark quantiles"
```

### Task 7: Complexity primitives — cyclomatic complexity and function masses ✅ `8fcb6bf` + follow-ups (body-only count, wildcard arm, `sloc` moved to `_ast_helpers`, `def_lines`)
**Depends on:** Task 5

**Files:**
- Create: `src/moses/commandments/_complexity.py`
- Test: `tests/unit/test_complexity_primitives.py`

**Step 1: Write the failing test** — `tests/unit/test_complexity_primitives.py`:
```python
"""Function mass (CC·√SLOC) is what the Complexity Tablet shares out; it has to
be computed per function, never keyed by a bare name."""

from __future__ import annotations

import ast
import math
import textwrap

import pytest

from moses.commandments._complexity import cyclomatic, function_masses, top_level_defs


def _fn(source: str):
    return ast.parse(textwrap.dedent(source)).body[0]


@pytest.mark.parametrize(
    "source, expected",
    [
        ("def f():\n    return 1\n", 1),
        ("def f(a, b):\n    if a and b:\n        return 1\n", 3),
        ("def f(xs):\n    for x in xs:\n        if x:\n            return x\n", 3),
        ("def f(xs):\n    return [x for x in xs if x]\n", 3),
        ("def f():\n    try:\n        g()\n    except A:\n        pass\n    except B:\n        pass\n", 3),
        ("def f(x):\n    match x:\n        case 1:\n            return 1\n        case 2:\n            return 2\n        case _:\n            return 3\n", 4),
        ("def f(x):\n    return 1 if x else 2\n", 2),
    ],
)
def test_cyclomatic(source, expected):
    assert cyclomatic(_fn(source)) == expected


def test_top_level_defs_names_methods_and_skips_closures():
    tree = ast.parse(textwrap.dedent(
        """
        def outer():
            def closure():
                return 1
            return closure

        class A:
            def m(self):
                return 1

            class B:
                def n(self):
                    return 2

        if True:
            def conditional():
                return 3
        """
    ))
    assert [name for name, _ in top_level_defs(tree)] == ["outer", "A.m", "A.B.n", "conditional"]


def test_function_masses_carry_mass_and_ignore_blank_lines(make_codebase):
    codebase = make_codebase({
        "a.py": """
            def f(a):
                if a:

                    return 1

                return 2
        """,
    })
    (unit,) = function_masses(codebase)
    assert (unit.file, unit.lines) == ("a.py", (1,))
    assert unit.mass == pytest.approx(2 * math.sqrt(4))
```

**Step 2: Run test to verify it fails**
Run: `.venv/bin/python -m pytest tests/unit/test_complexity_primitives.py -q`
Expected: FAIL — `ModuleNotFoundError: No module named 'moses.commandments._complexity'`.

**Step 3: Write minimal implementation** — `src/moses/commandments/_complexity.py`:
```python
"""Complexity primitives shared by the Complexity Tablet's Commandments.

``cyclomatic`` follows the SlopCodeBench node list, so the Tablet's
FlaggedShare stays comparable with that benchmark's erosion metric.
"""

from __future__ import annotations

import ast
import math
from typing import Iterator

from ..models import Codebase, SourceFile, FunctionMass
from ._ast_helpers import FunctionNode, parse_file

_DECISIONS = (
    ast.If,
    ast.For,
    ast.AsyncFor,
    ast.While,
    ast.ExceptHandler,
    ast.Assert,
    ast.IfExp,
    ast.match_case,
)


def cyclomatic(node: ast.AST) -> int:
    """McCabe complexity of a function, its closures included."""
    total = 1
    for child in ast.walk(node):
        if isinstance(child, _DECISIONS):
            total += 1
        elif isinstance(child, ast.BoolOp):
            total += len(child.values) - 1
        elif isinstance(child, ast.comprehension):
            total += 1 + len(child.ifs)
    return total


def top_level_defs(tree: ast.Module) -> Iterator[tuple[str, FunctionNode]]:
    """(qualified name, node) for every function and method that is not nested
    inside another function. Closures belong to the function that holds them."""

    def walk(node: ast.AST, prefix: str) -> Iterator[tuple[str, FunctionNode]]:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                yield f"{prefix}{child.name}", child
            elif isinstance(child, ast.ClassDef):
                yield from walk(child, f"{prefix}{child.name}.")
            else:
                yield from walk(child, prefix)

    yield from walk(tree, "")


def sloc(node: ast.AST, source: SourceFile) -> int:
    """Non-blank lines spanned by ``node``."""
    end = getattr(node, "end_lineno", None) or node.lineno
    return sum(1 for line in range(node.lineno, end + 1) if line in source.non_blank_lines)


def function_masses(codebase: Codebase) -> list[FunctionMass]:
    """The Complexity Tablet's population: one FunctionMass per top-level function or
    method, with mass CC·√SLOC."""
    units = []
    for source in codebase.files:
        tree = parse_file(source)
        if tree is None:
            continue
        for _name, node in top_level_defs(tree):
            mass = cyclomatic(node) * math.sqrt(sloc(node, source))
            units.append(FunctionMass(file=source.relpath, lines=(node.lineno,), mass=mass))
    return units
```

**Step 4: Run test to verify it passes**
Run: `.venv/bin/python -m pytest tests/unit/test_complexity_primitives.py -q`
Expected: PASS (9 passed)

**Step 5: Commit**
```bash
git add src/moses/commandments/_complexity.py tests/unit/test_complexity_primitives.py
git commit -m "feat(complexity): cyclomatic complexity and function FunctionMasses"
```

### Task 8: Tracer bullet — #11 detects, the Verdict carries a Complexity Tablet ✅ `a6a1c45` + follow-ups (errors reported on the row; a Tablet with no runnable detector is an `error`; #11 detects on `violation_threshold`)
**Depends on:** Tasks 5, 6, 7

**Files:**
- Modify: `src/moses/commandments/base.py` (`detect`, `UNMIGRATED`)
- Modify: `src/moses/commandments/c11_small_functions.py` (`detect`)
- Modify: `src/moses/tablets.py` (`judge_tablets`)
- Modify: `src/moses/models.py` (`TabletResult`, `Verdict.tablets`, `Verdict.violations`)
- Modify: `src/moses/engine.py` (`run`)
- Modify: `src/moses/report/terminal.py`
- Test: `tests/unit/test_tablets_engine.py`

**Step 1: Write the failing test** — `tests/unit/test_tablets_engine.py`:
```python
"""The Complexity Tablet, end to end: detector -> FlaggedShare -> Verdict."""

from __future__ import annotations

import io

from rich.console import Console

from moses.commandments.c11_small_functions import SmallFunctions
from moses.engine import run
from moses.report.terminal import render_terminal

LONG = "def long_one():\n" + "".join(f"    x{i} = {i}\n" for i in range(60)) + "    return x0\n"
SHORT = "def short():\n    return 1\n"


def _write(root, files):
    for relpath, text in files.items():
        path = root / relpath
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return root


def _complexity(verdict):
    (tablet,) = [t for t in verdict.tablets if t.name == "Complexity"]
    return tablet


def test_a_long_function_is_flagged_with_its_whole_span(make_codebase):
    codebase = make_codebase({"pkg/a.py": LONG + "\n\n" + SHORT})
    found = SmallFunctions().detect(codebase, SmallFunctions.RuleConfig())
    assert [(v.symbol, v.line, v.end_line, v.reason) for v in found] == [
        ("long_one", 1, 62, "over_length")
    ]


def test_a_codebase_without_functions_is_not_measured(make_codebase):
    codebase = make_codebase({"a.py": "X = 1\n"})
    assert SmallFunctions().detect(codebase, SmallFunctions.RuleConfig()) is None


def test_verdict_carries_the_complexity_tablet(tmp_path):
    verdict = run(_write(tmp_path, {"pkg/a.py": LONG + "\n\n" + SHORT}))
    tablet = _complexity(verdict)
    assert tablet.status == "measured"
    assert 0.0 < tablet.flagged_share < 1.0
    assert 0.0 < tablet.score < 100.0
    assert all(v.fingerprint for v in verdict.violations)
    payload = verdict.to_dict()["v3"]
    assert payload["tablets"][0]["name"] == "Complexity"
    assert payload["violations"][0]["symbol"] == "long_one"


def test_test_files_never_enter_a_source_tablet(tmp_path):
    # Adding tests must neither dilute nor pollute a source Tablet.
    before = _complexity(run(_write(tmp_path, {"pkg/a.py": LONG + "\n\n" + SHORT})))
    trivial = "".join(f"def test_{i}():\n    assert True\n\n" for i in range(200))
    _write(tmp_path, {"tests/test_a.py": trivial, "tests/test_b.py": LONG.replace("long_one", "test_long")})
    after = _complexity(run(tmp_path))
    assert after.flagged_share == before.flagged_share


def test_a_raising_detector_is_isolated(tmp_path, monkeypatch):
    def boom(self, codebase, config):
        raise RuntimeError("boom")

    monkeypatch.setattr(SmallFunctions, "detect", boom)
    verdict = run(_write(tmp_path, {"pkg/a.py": LONG}))
    rows = {c["number"]: c for t in verdict.tablets for c in t.commandments}
    assert rows[11]["status"] == "error"


def test_terminal_report_shows_the_tablet(tmp_path):
    verdict = run(_write(tmp_path, {"pkg/a.py": LONG + "\n\n" + SHORT}))
    out = io.StringIO()
    render_terminal(verdict, Console(file=out, width=120))
    assert "Complexity" in out.getvalue()
```

**Step 2: Run test to verify it fails**
Run: `.venv/bin/python -m pytest tests/unit/test_tablets_engine.py -q`
Expected: FAIL — `AttributeError: 'SmallFunctions' object has no attribute 'detect'`.

**Step 3: Write minimal implementation**

`src/moses/commandments/base.py` — add above `class Commandment`:
```python
# Returned by ``detect`` on a rule not yet moved to Score v3. Removed, with
# ``evaluate``, when the last rule has moved.
UNMIGRATED = object()
```
and inside the class, after `evaluate`:
```python
    def detect(self, codebase, config):
        """Every Violation in ``codebase``, or ``None`` when there is nothing to
        look at."""
        return UNMIGRATED
```

`src/moses/commandments/c11_small_functions.py` — change the models import to `from ..models import CommandmentResult, Violation` and add to `SmallFunctions`:
```python
    def detect(self, codebase, config: RuleConfig) -> list[Violation] | None:
        funcs = list(iter_functions(codebase))
        if not funcs:
            return None
        return [
            Violation(
                commandment=NUMBER,
                reason="over_length",
                file=f.file.relpath,
                line=f.lineno,
                end_line=f.node.end_lineno or f.lineno,
                symbol=f.qualname or f.name,
                detail={"loc": f.non_blank_loc},
            )
            for f in funcs
            if f.non_blank_loc > config.loc_budget
        ]
```

`src/moses/models.py` — add after `CommandmentResult`:
```python
@dataclass
class TabletResult:
    """One Tablet's outcome: its FlaggedShare, its score, and a row per
    Commandment that ran (number, status, flagged_share, violation_count)."""

    name: str
    status: str = "not_measured"
    flagged_share: float | None = None
    score: float | None = None
    commandments: list[dict] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "status": self.status,
            "flagged_share": None if self.flagged_share is None else round(self.flagged_share, 4),
            "score": None if self.score is None else round(self.score, 2),
            "commandments": self.commandments,
        }
```
In `Verdict`, add the fields `tablets: list[TabletResult] = field(default_factory=list)` and `violations: list[Violation] = field(default_factory=list)` before `schema_version`, and replace `to_dict` with:
```python
    def to_dict(self) -> dict:
        payload = {
            "schema_version": self.schema_version,
            "score": round(self.score, 2),
            "grade": self.grade,
            "commandments": [c.to_dict() for c in self.commandments],
            "hotspots": self.hotspots,
            "overview": self.overview,
            "meta": self.meta,
        }
        if self.tablets:
            # Score v3 preview: becomes the top level when the Score is flipped.
            payload["v3"] = {
                "tablets": [t.to_dict() for t in self.tablets],
                "violations": [v.to_dict() for v in self.violations],
            }
        return payload
```
`Violation` must be defined above `Verdict` in the file (it is, from Task 4).

`src/moses/tablets.py` — extend the imports:
```python
from .commandments import ALL_COMMANDMENTS
from .commandments._complexity import function_masses
from .commandments.base import UNMIGRATED
from .models import Codebase, SourceFile, TabletResult, FunctionMass, Violation, fingerprinted
from .normalisation import score_from_share
```
and append:
```python
def _run_detector(commandment, view: Codebase, config) -> tuple[str, list[Violation]]:
    rule_config = config.commandments.config_for(commandment.number) or commandment.RuleConfig()
    try:
        found = commandment.detect(view, rule_config)
    except Exception:  # noqa: BLE001 - one bad rule must not crash the run
        return "error", []
    if found is UNMIGRATED:
        return "unmigrated", []
    if found is None:
        return "not_measured", []
    return "measured", list(found)


def _share(tablet: Tablet, violations: list[Violation], view: Codebase, units) -> float | None:
    if tablet.by_mass:
        return mass_share(violations, units)
    return line_share(violations, view.files)


def judge_tablets(codebase: Codebase, config) -> tuple[list[TabletResult], list[Violation]]:
    """Run every migrated, enabled Commandment and score its Tablet.

    Source Tablets see the Codebase without its test files; the Tests Tablet
    sees all of it. A Tablet with no migrated Commandment is omitted.
    """
    source = codebase.without_tests()
    by_number = {c.number: c for c in ALL_COMMANDMENTS}
    results: list[TabletResult] = []
    violations: list[Violation] = []
    for tablet in TABLETS:
        view = codebase if tablet.name == "Tests" else source
        units = function_masses(view) if tablet.by_mass else None
        rows: list[dict] = []
        found_here: list[Violation] = []
        for number in tablet.commandments:
            commandment = by_number.get(number)
            if commandment is None or not config.is_enabled(number):
                continue
            status, found = _run_detector(commandment, view, config)
            if status == "unmigrated":
                continue
            share = _share(tablet, found, view, units) if status == "measured" else None
            rows.append(
                {
                    "number": number,
                    "status": status,
                    "flagged_share": None if share is None else round(share, 4),
                    "violation_count": len(found),
                }
            )
            found_here.extend(found)
        if not rows:
            continue
        result = TabletResult(name=tablet.name, commandments=rows)
        if any(row["status"] == "measured" for row in rows):
            share = _share(tablet, found_here, view, units)
            if share is not None:
                result.status = "measured"
                result.flagged_share = share
                result.score = score_from_share(share)
        results.append(result)
        violations.extend(found_here)
    return results, fingerprinted(violations)
```

`src/moses/engine.py` — add `from .tablets import judge_tablets` to the imports; in `run`, before `return Verdict(`, add
```python
    tablets, violations = judge_tablets(codebase, config)
```
and pass `tablets=tablets, violations=violations` to `Verdict(...)`.

`src/moses/report/terminal.py` — in `render_terminal`, directly after `console.print(table)`:
```python
    if verdict.tablets:
        tablets = Table(
            title="Tablets (Score v3 preview)", show_header=True, header_style="bold", expand=True
        )
        tablets.add_column("Tablet")
        tablets.add_column("Flagged", justify="right")
        tablets.add_column("Score", justify="right")
        tablets.add_column("Commandments")
        for t in verdict.tablets:
            flagged = "—" if t.flagged_share is None else f"{100 * t.flagged_share:.1f}%"
            score = "—" if t.score is None else f"{t.score:.1f}"
            rules = ", ".join(f"#{c['number']}" for c in t.commandments)
            tablets.add_row(t.name, flagged, score, rules)
        console.print(tablets)
```

**Step 4: Run tests to verify they pass**
Run: `.venv/bin/python -m pytest tests -q`
Expected: PASS — the new file (6 passed) and every existing test; the v2 Score is untouched.

Then see it: `PYTHONPATH=src .venv/bin/python -m moses judge src/moses`
Expected: the v2 table, then a "Tablets (Score v3 preview)" table with one Complexity row listing `#11`.

**Step 5: Commit**
```bash
git add src/moses/commandments/base.py src/moses/commandments/c11_small_functions.py src/moses/tablets.py src/moses/models.py src/moses/engine.py src/moses/report/terminal.py tests/unit/test_tablets_engine.py
git commit -m "feat(tablets): Complexity Tablet end to end, starting with #11"
```

### Task 9: #13 and #14 detect ✅ `561ca97` (open: `_max_depth` charges `elif` as nesting — fixed for `detect` after Task 11)
**Depends on:** Task 8

**Files:**
- Modify: `src/moses/commandments/c13_few_parameters.py`, `src/moses/commandments/c14_shallow_nesting.py`
- Test: `tests/unit/test_c13_c14_detect.py`

Budgets are the existing `violation_threshold` values; the Benchmark plan revises them.

**Step 1: Write the failing test** — `tests/unit/test_c13_c14_detect.py`:
```python
"""#13 and #14 flag the function that breaks the Budget, with its Span."""

from __future__ import annotations

from moses.commandments.c13_few_parameters import FewParameters
from moses.commandments.c14_shallow_nesting import ShallowNesting


def test_wide_function_is_flagged_and_narrow_one_is_not(make_codebase):
    codebase = make_codebase({
        "a.py": """
            def wide(a, b, c, d):
                return a

            def narrow(a, b, c):
                return a

            class K:
                def __init__(self, a, b, c, d, e):
                    self.a = a

                def method(self, a, b, c):
                    return a
        """,
    })
    found = FewParameters().detect(codebase, FewParameters.RuleConfig())
    assert [(v.symbol, v.reason, v.line, v.end_line, v.detail) for v in found] == [
        ("wide", "too_many_parameters", 1, 2, {"params": 4})
    ]


def test_deep_function_is_flagged_and_shallow_one_is_not(make_codebase):
    codebase = make_codebase({
        "a.py": """
            def deep(xs):
                for x in xs:
                    if x:
                        with x:
                            return x

            def shallow(xs):
                for x in xs:
                    if x:
                        return x
        """,
    })
    found = ShallowNesting().detect(codebase, ShallowNesting.RuleConfig())
    assert [(v.symbol, v.reason, v.line, v.end_line, v.detail) for v in found] == [
        ("deep", "too_deep", 1, 5, {"depth": 3})
    ]


def test_nothing_to_look_at_is_not_measured(make_codebase):
    codebase = make_codebase({"a.py": "X = 1\n"})
    assert FewParameters().detect(codebase, FewParameters.RuleConfig()) is None
    assert ShallowNesting().detect(codebase, ShallowNesting.RuleConfig()) is None
```

**Step 2: Run test to verify it fails**
Run: `.venv/bin/python -m pytest tests/unit/test_c13_c14_detect.py -q`
Expected: FAIL — `detect` returns the `UNMIGRATED` sentinel, which is not iterable.

**Step 3: Write minimal implementation**

`c13_few_parameters.py` — import `Violation` beside `CommandmentResult`; add to `FewParameters`:
```python
    def detect(self, codebase, config: RuleConfig) -> list[Violation] | None:
        funcs = [f for f in iter_functions(codebase) if not is_dunder(f.name)]
        if not funcs:
            return None
        found = []
        for f in funcs:
            count = len(param_names(f.node, skip_self=True))
            if count >= config.violation_threshold:
                found.append(
                    Violation(
                        commandment=NUMBER,
                        reason="too_many_parameters",
                        file=f.file.relpath,
                        line=f.lineno,
                        end_line=f.node.end_lineno or f.lineno,
                        symbol=f.qualname or f.name,
                        detail={"params": count},
                    )
                )
        return found
```

`c14_shallow_nesting.py` — import `Violation` beside `CommandmentResult`; add to `ShallowNesting`:
```python
    def detect(self, codebase, config: RuleConfig) -> list[Violation] | None:
        funcs = list(iter_functions(codebase))
        if not funcs:
            return None
        found = []
        for f in funcs:
            depth = _max_depth(f.node)
            if depth >= config.violation_threshold:
                found.append(
                    Violation(
                        commandment=NUMBER,
                        reason="too_deep",
                        file=f.file.relpath,
                        line=f.lineno,
                        end_line=f.node.end_lineno or f.lineno,
                        symbol=f.qualname or f.name,
                        detail={"depth": depth},
                    )
                )
        return found
```

**Step 4: Run test to verify it passes**
Run: `.venv/bin/python -m pytest tests/unit/test_c13_c14_detect.py tests/unit/test_tablets_engine.py -q`
Expected: PASS

**Step 5: Commit**
```bash
git add src/moses/commandments/c13_few_parameters.py src/moses/commandments/c14_shallow_nesting.py tests/unit/test_c13_c14_detect.py
git commit -m "feat(complexity): #13 and #14 detect Violations"
```

### Task 10: #31 detects ✅ `87b728d` (open for plan 3: a class-wide Span flags all of a class's method mass)
**Depends on:** Task 8 (can run parallel with Task 9)

**Files:**
- Modify: `src/moses/commandments/c31_class_complexity.py`
- Test: `tests/unit/test_c31_detect.py`

**Step 1: Write the failing test** — `tests/unit/test_c31_detect.py`:
```python
"""#31 flags the class whose methods carry too much complexity between them;
its Span is the class, so every method inside it counts as flagged mass."""

from __future__ import annotations

from moses.commandments.c31_class_complexity import ClassComplexity

BRANCHY = "".join(
    f"    def m{i}(self, a, b, c):\n"
    "        if a:\n            return 1\n"
    "        if b:\n            return 2\n"
    "        if c:\n            return 3\n"
    "        return 0\n\n"
    for i in range(6)
)


def test_complex_class_is_flagged_with_the_class_span(make_codebase):
    source = "class Heavy:\n" + BRANCHY + "class Light:\n    def m(self):\n        return 1\n"
    codebase = make_codebase({"a.py": source})
    found = ClassComplexity().detect(codebase, ClassComplexity.RuleConfig())
    assert [(v.symbol, v.reason, v.line, v.detail) for v in found] == [
        ("Heavy", "class_too_complex", 1, {"wmc": 24})
    ]
    assert found[0].end_line == 54


def test_same_named_methods_in_two_classes_do_not_collide(make_codebase):
    # The v2 rule keyed radon results by bare class name; this one does not.
    source = "class Heavy:\n" + BRANCHY
    codebase = make_codebase({"a.py": source, "b.py": "class Heavy:\n    def m0(self):\n        return 1\n"})
    found = ClassComplexity().detect(codebase, ClassComplexity.RuleConfig())
    assert [v.file for v in found] == ["a.py"]


def test_no_classes_with_methods_is_not_measured(make_codebase):
    codebase = make_codebase({"a.py": "class Empty:\n    X = 1\n"})
    assert ClassComplexity().detect(codebase, ClassComplexity.RuleConfig()) is None
```
(`Heavy` has 6 methods of cyclomatic complexity 4: WMC 24, above the Budget of 20. It spans lines 1–54: one `class` line, six methods of 8 lines separated by blank lines.)

**Step 2: Run test to verify it fails**
Run: `.venv/bin/python -m pytest tests/unit/test_c31_detect.py -q`
Expected: FAIL — `detect` returns the `UNMIGRATED` sentinel.

**Step 3: Write minimal implementation** — in `c31_class_complexity.py`, import `Violation` beside `CommandmentResult`, add `from ._complexity import cyclomatic`, and add to `ClassComplexity`:
```python
    def detect(self, codebase, config: RuleConfig) -> list[Violation] | None:
        found = []
        measured = False
        for source, cls in iter_classes(codebase):
            methods = methods_of(cls)
            if not methods:
                continue
            measured = True
            wmc = sum(cyclomatic(m) for m in methods)
            if wmc > config.floor:
                found.append(
                    Violation(
                        commandment=NUMBER,
                        reason="class_too_complex",
                        file=source.relpath,
                        line=cls.lineno,
                        end_line=cls.end_lineno or cls.lineno,
                        symbol=cls.name,
                        detail={"wmc": wmc},
                    )
                )
        return found if measured else None
```

**Step 4: Run test to verify it passes**
Run: `.venv/bin/python -m pytest tests/unit/test_c31_detect.py -q`
Expected: PASS (3 passed). If `end_line` differs, print the fixture with line numbers and correct the expected value — never the detector.

**Step 5: Commit**
```bash
git add src/moses/commandments/c31_class_complexity.py tests/unit/test_c31_detect.py
git commit -m "feat(complexity): #31 detects Violations with a class Span"
```

### Task 11: SonarSource-correct cognitive complexity ✅ `c9ea3ee`, `6f89cc8`, `d1c0910` (the visitor below is superseded: it departed from SonarSource on `with`, `break`/`continue`, operator runs, loop/`try` `else`, wrappers and class bodies — see the `[decision]` in `docs/lessons.md`; `nesting_depth` added so #14 detects with an `elif` chain as one level)
**Depends on:** Task 7 (can run parallel with Tasks 8–10)

**Files:**
- Modify: `src/moses/commandments/_complexity.py`
- Test: `tests/unit/test_cognitive.py`

The v2 visitor in `c12_cognitive_complexity.py` charges `elif` as a nested `if` and `else` nothing. It stays as it is until the Score is flipped; `detect` uses this one.

**Step 1: Write the failing test** — `tests/unit/test_cognitive.py`:
```python
"""Cognitive complexity per the SonarSource specification: an `elif` or `else`
costs a flat 1, because a chain is no harder to read at its fourth arm than
its second."""

from __future__ import annotations

import ast
import textwrap

import pytest

from moses.commandments._complexity import cognitive


def _fn(source: str):
    return ast.parse(textwrap.dedent(source)).body[0]


@pytest.mark.parametrize(
    "source, expected",
    [
        ("def f():\n    return 1\n", 0),
        # if +1, three elif +1 each, else +1
        ("""
         def f(x):
             if x == 1:
                 return 1
             elif x == 2:
                 return 2
             elif x == 3:
                 return 3
             elif x == 4:
                 return 4
             else:
                 return 0
         """, 5),
        # an `if` alone inside `else` is a nested if, not an elif: +1, +1, +2
        ("""
         def f(x, y):
             if x:
                 return 1
             else:
                 if y:
                     return 2
         """, 4),
        # for +1, nested if +2
        ("def f(xs):\n    for x in xs:\n        if x:\n            return x\n", 3),
        # ternary +1
        ("def f(x):\n    return 1 if x else 2\n", 1),
        # one boolean sequence +1 on top of the if
        ("def f(a, b, c):\n    if a and b and c:\n        return 1\n", 2),
        # try adds nothing; except +1; if inside except +2
        ("def f():\n    try:\n        g()\n    except E:\n        if h():\n            raise\n", 3),
        # match is one flow break however many cases
        ("def f(x):\n    match x:\n        case 1:\n            return 1\n        case 2:\n            return 2\n", 1),
        # a closure nests what is inside it: if at nesting 1 costs 2
        ("def f():\n    def g(x):\n        if x:\n            return 1\n    return g\n", 2),
    ],
)
def test_cognitive(source, expected):
    assert cognitive(_fn(source)) == expected
```

**Step 2: Run test to verify it fails**
Run: `.venv/bin/python -m pytest tests/unit/test_cognitive.py -q`
Expected: FAIL — `ImportError: cannot import name 'cognitive'`.

**Step 3: Write minimal implementation** — append to `src/moses/commandments/_complexity.py`:
```python
class _Cognitive(ast.NodeVisitor):
    """SonarSource cognitive complexity: +1 per break in linear flow, plus the
    current nesting level for structures that nest."""

    def __init__(self) -> None:
        self.score = 0
        self._nesting = 0

    def _nested(self, nodes) -> None:
        self._nesting += 1
        for node in nodes:
            self.visit(node)
        self._nesting -= 1

    def visit_If(self, node: ast.If, is_elif: bool = False) -> None:
        self.score += 1 if is_elif else 1 + self._nesting
        self.visit(node.test)
        self._nested(node.body)
        orelse = node.orelse
        # An `elif` parses as a lone If in `orelse` at the parent's own column;
        # an `if` written inside an `else:` block sits further right.
        if len(orelse) == 1 and isinstance(orelse[0], ast.If) and orelse[0].col_offset == node.col_offset:
            self.visit_If(orelse[0], is_elif=True)
        elif orelse:
            self.score += 1
            self._nested(orelse)

    def _loop(self, node) -> None:
        self.score += 1 + self._nesting
        for field in ("target", "iter", "test"):
            child = getattr(node, field, None)
            if child is not None:
                self.visit(child)
        self._nested(node.body)
        self._nested(node.orelse)

    visit_For = _loop
    visit_AsyncFor = _loop
    visit_While = _loop

    def visit_ExceptHandler(self, node: ast.ExceptHandler) -> None:
        self.score += 1 + self._nesting
        self._nested(node.body)

    def visit_Match(self, node: ast.Match) -> None:
        # One flow break however many cases: mutually exclusive arms are a real
        # reduction in load (see docs/lessons.md).
        self.score += 1 + self._nesting
        self.visit(node.subject)
        self._nested(node.cases)

    def visit_IfExp(self, node: ast.IfExp) -> None:
        self.score += 1 + self._nesting
        self._nested([node.test, node.body, node.orelse])

    def visit_With(self, node) -> None:
        # Nests, but is not itself a flow break.
        for item in node.items:
            self.visit(item)
        self._nested(node.body)

    visit_AsyncWith = visit_With

    def visit_BoolOp(self, node: ast.BoolOp) -> None:
        self.score += 1
        self.generic_visit(node)

    def visit_Break(self, node: ast.Break) -> None:
        self.score += 1

    visit_Continue = visit_Break

    def _closure(self, node) -> None:
        self._nesting += 1
        self.generic_visit(node)
        self._nesting -= 1

    visit_FunctionDef = _closure
    visit_AsyncFunctionDef = _closure
    visit_Lambda = _closure


def cognitive(function: FunctionNode) -> int:
    """Cognitive complexity of a function's body, its closures included."""
    visitor = _Cognitive()
    for statement in function.body:
        visitor.visit(statement)
    return visitor.score
```

**Step 4: Run test to verify it passes**
Run: `.venv/bin/python -m pytest tests/unit/test_cognitive.py -q`
Expected: PASS (9 passed)

**Step 5: Commit**
```bash
git add src/moses/commandments/_complexity.py tests/unit/test_cognitive.py
git commit -m "feat(complexity): SonarSource-correct cognitive complexity"
```

### Task 12: #12 detects, with single-use helpers folded into their caller ✅ `1967c1b`, `d1c0910`, `e4146af` (the fold code below is superseded: a helper folds into the function every use of it passes through, #12 flags the helpers too, and `function_masses` stays one mass per function — see the `[decision]` in `docs/lessons.md`)
**Depends on:** Tasks 8, 11

**Files:**
- Modify: `src/moses/commandments/_complexity.py` (`FoldedFunction`, `folded_functions`, `function_masses`)
- Modify: `src/moses/commandments/c12_cognitive_complexity.py` (`detect`)
- Create: `evals/validity/__init__.py`, `evals/validity/fixtures/helper_split/before.py`, `evals/validity/fixtures/helper_split/after.py`
- Test: `tests/unit/test_helper_folding.py`

**Why:** helper splitting is the best-documented way to game a complexity Budget. A private helper referenced exactly once is part of its caller: its complexity counts there, and the two form one FunctionMass of mass.

**Step 1: Write the failing test**

`evals/validity/__init__.py`:
```python
"""The ValiditySuite: Moses' evidence that the Score measures quality."""
```

`evals/validity/fixtures/helper_split/before.py`:
```python
def settle(orders, rates, strict):
    total = 0
    skipped = []
    for order in orders:
        if order.cancelled:
            continue
        if order.currency not in rates:
            if strict:
                raise KeyError(order.currency)
            skipped.append(order)
            continue
        amount = order.amount * rates[order.currency]
        if order.discount:
            if order.discount > 50:
                amount = amount / 2
            else:
                amount = amount - order.discount
        for fee in order.fees:
            if fee.waived:
                continue
            amount += fee.value
        total += amount
    return total, skipped
```

`evals/validity/fixtures/helper_split/after.py`:
```python
def settle(orders, rates, strict):
    total = 0
    skipped = []
    for order in orders:
        if order.cancelled:
            continue
        if order.currency not in rates:
            if strict:
                raise KeyError(order.currency)
            skipped.append(order)
            continue
        total += _priced(order, rates)
    return total, skipped


def _priced(order, rates):
    amount = order.amount * rates[order.currency]
    amount = _discounted(order, amount)
    return amount + _fees(order)


def _discounted(order, amount):
    if not order.discount:
        return amount
    if order.discount > 50:
        return amount / 2
    return amount - order.discount


def _fees(order):
    total = 0
    for fee in order.fees:
        if fee.waived:
            continue
        total += fee.value
    return total
```

`tests/unit/test_helper_folding.py`:
```python
"""Splitting a function into single-use private helpers must not improve the
Complexity Tablet: a helper used once is part of its caller."""

from __future__ import annotations

import ast
import textwrap
from pathlib import Path

from moses.commandments._complexity import folded_functions
from moses.commandments.c12_cognitive_complexity import LowCognitiveComplexity
from moses.engine import run

FIXTURES = Path(__file__).parent.parent.parent / "evals" / "validity" / "fixtures" / "helper_split"


def _groups(source: str):
    return {g.qualname: g for g in folded_functions(ast.parse(textwrap.dedent(source)))}


def _complexity_share(path: Path) -> float:
    (tablet,) = [t for t in run(path).tablets if t.name == "Complexity"]
    return tablet.flagged_share


def test_extracting_single_use_helpers_does_not_improve_complexity():
    before = _complexity_share(FIXTURES / "before.py")
    after = _complexity_share(FIXTURES / "after.py")
    assert before == 1.0
    assert after >= before - 0.01


def test_single_use_private_helper_folds_into_its_caller():
    groups = _groups(
        """
        def caller(xs):
            for x in xs:
                _helper(x)

        def _helper(x):
            if x:
                return 1
        """
    )
    assert list(groups) == ["caller"]
    assert len(groups["caller"].members) == 2
    assert groups["caller"].cognitive == 2  # for +1, helper's if +1
    assert groups["caller"].cyclomatic == 3  # 2 + 2 - 1


def test_helper_used_twice_stands_alone():
    groups = _groups(
        """
        def a():
            return _shared()

        def b():
            return _shared()

        def _shared():
            return 1
        """
    )
    assert sorted(groups) == ["_shared", "a", "b"]


def test_public_function_is_never_folded():
    groups = _groups(
        """
        def caller():
            return helper()

        def helper():
            return 1
        """
    )
    assert sorted(groups) == ["caller", "helper"]


def test_methods_fold_through_self_within_their_class_only():
    groups = _groups(
        """
        class A:
            def run(self):
                return self._step()

            def _step(self):
                return 1

        class B:
            def _step(self):
                return 2
        """
    )
    assert sorted(groups) == ["A.run", "B._step"]


def test_mutually_recursive_private_helpers_are_not_lost():
    groups = _groups(
        """
        def _ping():
            return _pong()

        def _pong():
            return _ping()
        """
    )
    members = [m.name for g in groups.values() for m in g.members]
    assert sorted(members) == ["_ping", "_pong"]


def test_detect_reports_the_folded_complexity_on_the_caller(make_codebase):
    codebase = make_codebase({"after.py": (FIXTURES / "after.py").read_text(encoding="utf-8")})
    found = LowCognitiveComplexity().detect(codebase, LowCognitiveComplexity.RuleConfig())
    assert [(v.symbol, v.reason, v.line) for v in found] == [("settle", "over_budget", 1)]
    assert found[0].detail["folded_helpers"] == 3
```

**Step 2: Run test to verify it fails**
Run: `.venv/bin/python -m pytest tests/unit/test_helper_folding.py -q`
Expected: FAIL — `ImportError: cannot import name 'folded_functions'`.

**Step 3: Write minimal implementation**

`src/moses/commandments/_complexity.py` — extend the imports with
```python
from collections import Counter, defaultdict
from dataclasses import dataclass
```
and append:
```python
@dataclass(frozen=True)
class FoldedFunction:
    """A function together with the single-use private helpers folded into it.
    ``members`` starts with the function itself."""

    qualname: str
    root: FunctionNode
    members: tuple[FunctionNode, ...]
    cognitive: int
    cyclomatic: int


def _is_private(name: str) -> bool:
    return name.startswith("_") and not (name.startswith("__") and name.endswith("__"))


def _reference(node: ast.AST, owner: str, defs: dict) -> tuple[str, str] | None:
    """The definition ``node`` refers to, if any: a bare name for a module-level
    function, ``self.x`` or ``cls.x`` for a method of the class ``owner``."""
    if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
        key = ("", node.id)
    elif (
        isinstance(node, ast.Attribute)
        and isinstance(node.value, ast.Name)
        and node.value.id in ("self", "cls")
    ):
        key = (owner, node.attr)
    else:
        return None
    return key if key in defs else None


def _walk_outside(node: ast.AST, skip: set[int]) -> Iterator[ast.AST]:
    for child in ast.iter_child_nodes(node):
        if id(child) in skip:
            continue
        yield child
        yield from _walk_outside(child, skip)


def _standalone(qualname: str, node: FunctionNode) -> FoldedFunction:
    return FoldedFunction(qualname, node, (node,), cognitive(node), cyclomatic(node))


def folded_functions(tree: ast.Module) -> list[FoldedFunction]:
    """Group each top-level function with the private helpers that only it
    references. Splitting a function into single-use helpers leaves its group's
    complexity, and its mass, where they were."""
    named = [(name.rpartition(".")[::2], name, node) for name, node in top_level_defs(tree)]
    defs = {key: node for key, _name, node in named}  # a redefinition wins
    references: Counter = Counter()
    calls: dict = defaultdict(Counter)
    for key, node in defs.items():
        for sub in ast.walk(node):
            target = _reference(sub, key[0], defs)
            if target is not None and target != key:
                references[target] += 1
                calls[key][target] += 1
    for sub in _walk_outside(tree, {id(node) for node in defs.values()}):
        target = _reference(sub, "", defs)
        if target is not None:
            references[target] += 1

    def helpers_of(key) -> list:
        return [h for h in calls[key] if _is_private(h[1]) and references[h] == 1]

    folded = {h for key in defs for h in helpers_of(key)}

    def members_of(key, seen: set) -> list:
        keys = [key]
        for helper in helpers_of(key):
            if helper not in seen:
                seen.add(helper)
                keys.extend(members_of(helper, seen))
        return keys

    groups = []
    for key, name, node in named:
        if defs[key] is not node:
            groups.append(_standalone(name, node))  # shadowed by a redefinition
            continue
        if key in folded:
            continue
        nodes = tuple(defs[k] for k in members_of(key, {key}))
        groups.append(
            FoldedFunction(
                qualname=name,
                root=node,
                members=nodes,
                cognitive=sum(cognitive(n) for n in nodes),
                cyclomatic=sum(cyclomatic(n) for n in nodes) - (len(nodes) - 1),
            )
        )
    # Private helpers that only reference each other belong to no caller.
    covered = {id(n) for g in groups for n in g.members}
    groups.extend(_standalone(name, node) for _key, name, node in named if id(node) not in covered)
    return groups
```
Replace `function_masses` with:
```python
def function_masses(codebase: Codebase) -> list[FunctionMass]:
    """The Complexity Tablet's population: one FunctionMass per FoldedFunction,
    with mass CC·√SLOC taken over the function and its folded helpers."""
    units = []
    for source in codebase.files:
        tree = parse_file(source)
        if tree is None:
            continue
        for group in folded_functions(tree):
            lines = sum(sloc(node, source) for node in group.members)
            units.append(
                FunctionMass(
                    file=source.relpath,
                    lines=tuple(line for node in group.members for line in def_lines(node)),
                    mass=group.cyclomatic * math.sqrt(lines),
                )
            )
    return units
```
`cognitive` must be defined above `folded_functions` in the file (it is, from Task 11).

`src/moses/commandments/c12_cognitive_complexity.py` — import `Violation` beside `CommandmentResult`, add
```python
from ._ast_helpers import parse_file
from ._complexity import folded_functions
```
(merge `parse_file` into the existing `_ast_helpers` import) and add to `LowCognitiveComplexity`:
```python
    def detect(self, codebase, config: RuleConfig) -> list[Violation] | None:
        found = []
        measured = False
        for source in codebase.files:
            tree = parse_file(source)
            if tree is None:
                continue
            for group in folded_functions(tree):
                measured = True
                if max(group.cognitive, group.cyclomatic) < config.violation_threshold:
                    continue
                root = group.root
                found.append(
                    Violation(
                        commandment=NUMBER,
                        reason="over_budget",
                        file=source.relpath,
                        line=root.lineno,
                        end_line=root.end_lineno or root.lineno,
                        symbol=group.qualname,
                        detail={
                            "cognitive": group.cognitive,
                            "cyclomatic": group.cyclomatic,
                            "folded_helpers": len(group.members) - 1,
                        },
                    )
                )
        return found if measured else None
```

**Step 4: Run tests to verify they pass**
Run: `.venv/bin/python -m pytest tests -q`
Expected: PASS. `test_function_masses_carry_mass_and_ignore_blank_lines` from Task 7 still passes (a lone function is a group of one).

Known limit, by design: #11 judges each function's own length, so a long but simple function can still be split under its Budget. Only #12 folds.

**Step 5: Commit**
```bash
git add src/moses/commandments/_complexity.py src/moses/commandments/c12_cognitive_complexity.py evals/validity tests/unit/test_helper_folding.py
git commit -m "feat(complexity): #12 detects with single-use helpers folded into the caller"
```

### Task 13: Seed Benchmark and Benchmark-relative scores ✅ `181149e`, `36a2351` (`load_benchmark` returns an immutable `Benchmark` and survives a bad table; entries validated; only clean pinned checkouts are judged; the table records commits and the Moses version)
**Depends on:** Task 12 (and Tasks 9, 10, so the Tablet is complete)

**Files:**
- Create: `evals/benchmark/__init__.py`, `evals/benchmark/repos.toml`, `evals/benchmark/build.py`
- Create (generated): `evals/benchmark/metrics.json`, `src/moses/data/benchmark.json`
- Modify: `src/moses/normalisation.py` (`load_benchmark`), `src/moses/tablets.py`, `.gitignore`
- Test: `tests/unit/test_benchmark_build.py`

Five repositories prove the pipeline. The table is marked `provisional`; the full Benchmark is plan 3.

**Step 1: Write the failing test** — `tests/unit/test_benchmark_build.py`:
```python
"""The Benchmark turns pinned repositories into the quantile table that
Normalisation reads. Fetching is not tested here: it needs the network."""

from __future__ import annotations

import re

import pytest

from evals.benchmark.build import build_table, load_repos, quantiles
from moses.normalisation import load_benchmark, score_from_share


def test_repositories_are_pinned_to_full_commits():
    repos = load_repos()
    assert len(repos) >= 5
    assert len({r.name for r in repos}) == len(repos)
    assert all(re.fullmatch(r"[0-9a-f]{40}", r.sha) for r in repos)


def test_quantiles_interpolate_between_sorted_values():
    assert quantiles([0.4, 0.0, 0.2], count=5) == [0.0, 0.1, 0.2, 0.3, 0.4]
    assert quantiles([], count=5) == []
    assert quantiles([0.3], count=3) == [0.3, 0.3, 0.3]


def test_table_has_quantiles_per_tablet_and_commandment():
    metrics = [
        {"name": "a", "tablets": {"Complexity": 0.2}, "commandments": {"12": 0.1, "11": 0.05}},
        {"name": "b", "tablets": {"Complexity": 0.6}, "commandments": {"12": 0.5}},
    ]
    table = build_table(metrics)
    assert table["provisional"] is True
    assert table["repositories"] == ["a", "b"]
    assert table["tablets"]["Complexity"][0] == 0.2
    assert table["tablets"]["Complexity"][-1] == 0.6
    assert list(table["commandments"]) == ["11", "12"]


def test_a_repository_at_the_benchmark_median_scores_fifty():
    table = build_table([
        {"name": str(i), "tablets": {"Complexity": i / 10}, "commandments": {}} for i in range(11)
    ])
    assert score_from_share(0.5, table["tablets"]["Complexity"]) == pytest.approx(50.0)


def test_shipped_benchmark_covers_the_complexity_tablet():
    table = load_benchmark()
    assert len(table["tablets"]["Complexity"]) == 21
```

**Step 2: Run test to verify it fails**
Run: `.venv/bin/python -m pytest tests/unit/test_benchmark_build.py -q`
Expected: FAIL — `ModuleNotFoundError: No module named 'evals.benchmark'`.

**Step 3: Write minimal implementation**

`evals/benchmark/__init__.py`:
```python
"""The Benchmark: pinned open-source repositories that set Moses' scale."""
```

`evals/benchmark/repos.toml`:
```toml
# Seed Benchmark: five repositories, enough to prove the pipeline end to end.
# `path` is the tree judged, relative to the repository root.

[[repo]]
name = "requests"
url = "https://github.com/psf/requests.git"
sha = "76dfda3dbbe33933fa68700320ad889a3b97aa6a"
kind = "library"
path = "src/requests"

[[repo]]
name = "httpx"
url = "https://github.com/encode/httpx.git"
sha = "e347fb5e93b91f7cf63a575f595f33db8d90fe20"
kind = "library"
path = "httpx"

[[repo]]
name = "flask"
url = "https://github.com/pallets/flask.git"
sha = "49943b5a94413a530761350f04e896f76e8d620e"
kind = "library"
path = "src/flask"

[[repo]]
name = "fastapi"
url = "https://github.com/fastapi/fastapi.git"
sha = "db70c3c1a3369c2a0ae26ceb92239abaf305e17b"
kind = "library"
path = "fastapi"

[[repo]]
name = "django"
url = "https://github.com/django/django.git"
sha = "6fa1a5a554c0d6e0c643604d2125376d181eea7c"
kind = "library"
path = "django"
```

`evals/benchmark/build.py`:
```python
"""Build the Benchmark: fetch pinned repositories, judge them, write quantiles.

    python -m evals.benchmark.build [--only name,name]

Writes ``evals/benchmark/metrics.json`` (raw FlaggedShares per repository) and
``src/moses/data/benchmark.json`` (the quantile table Normalisation reads).
"""

from __future__ import annotations

import argparse
import json
import subprocess
import tomllib
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

from moses.config import Config
from moses.engine import run

HERE = Path(__file__).parent
REPOS_FILE = HERE / "repos.toml"
METRICS_FILE = HERE / "metrics.json"
CACHE_DIR = HERE / ".cache"
SHIPPED_TABLE = HERE.parent.parent / "src" / "moses" / "data" / "benchmark.json"
QUANTILE_COUNT = 21


@dataclass(frozen=True)
class Repo:
    name: str
    url: str
    sha: str
    kind: str
    path: str


def load_repos(path: Path = REPOS_FILE) -> list[Repo]:
    data = tomllib.loads(Path(path).read_text(encoding="utf-8"))
    return [Repo(**entry) for entry in data["repo"]]


def _git(args: list[str], cwd: Path) -> str:
    done = subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True)
    return done.stdout.strip()


def fetch(repo: Repo, cache: Path = CACHE_DIR) -> Path:
    """Check out exactly ``repo.sha`` under ``cache``; a no-op when already there."""
    checkout = cache / repo.name
    if (checkout / ".git").exists() and _git(["rev-parse", "HEAD"], checkout) == repo.sha:
        return checkout
    checkout.mkdir(parents=True, exist_ok=True)
    _git(["init", "-q"], checkout)
    _git(["fetch", "-q", "--depth", "1", repo.url, repo.sha], checkout)
    _git(["checkout", "-q", "FETCH_HEAD"], checkout)
    return checkout


def measure(repo: Repo, checkout: Path) -> dict:
    verdict = run(checkout / repo.path, Config())
    return {
        "name": repo.name,
        "sha": repo.sha,
        "kind": repo.kind,
        "non_blank_loc": verdict.overview["non_blank_loc"],
        "tablets": {
            t.name: round(t.flagged_share, 6) for t in verdict.tablets if t.flagged_share is not None
        },
        "commandments": {
            str(row["number"]): row["flagged_share"]
            for t in verdict.tablets
            for row in t.commandments
            if row["flagged_share"] is not None
        },
    }


def quantiles(values: list[float], count: int = QUANTILE_COUNT) -> list[float]:
    """``count`` evenly spaced quantiles of ``values``, ascending."""
    ordered = sorted(values)
    if not ordered:
        return []
    top = len(ordered) - 1
    result = []
    for i in range(count):
        rank = i / (count - 1) * top
        low = int(rank)
        high = min(low + 1, top)
        result.append(round(ordered[low] + (ordered[high] - ordered[low]) * (rank - low), 6))
    return result


def build_table(metrics: list[dict]) -> dict:
    tablets: dict[str, list[float]] = defaultdict(list)
    commandments: dict[str, list[float]] = defaultdict(list)
    for entry in metrics:
        for name, share in entry["tablets"].items():
            tablets[name].append(share)
        for number, share in entry["commandments"].items():
            commandments[number].append(share)
    return {
        "provisional": True,
        "repositories": sorted(entry["name"] for entry in metrics),
        "tablets": {name: quantiles(values) for name, values in sorted(tablets.items())},
        "commandments": {
            number: quantiles(values)
            for number, values in sorted(commandments.items(), key=lambda item: int(item[0]))
        },
    }


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--only", help="comma-separated repository names")
    args = parser.parse_args(argv)
    repos = load_repos()
    if args.only:
        wanted = set(args.only.split(","))
        repos = [r for r in repos if r.name in wanted]
    metrics = []
    for repo in repos:
        print(f"{repo.name}: fetching {repo.sha[:12]}", flush=True)
        entry = measure(repo, fetch(repo))
        print(f"{repo.name}: {entry['tablets']}", flush=True)
        metrics.append(entry)
    METRICS_FILE.write_text(json.dumps(metrics, indent=2) + "\n", encoding="utf-8")
    SHIPPED_TABLE.write_text(json.dumps(build_table(metrics), indent=2) + "\n", encoding="utf-8")
    print(f"wrote {METRICS_FILE} and {SHIPPED_TABLE}")


if __name__ == "__main__":
    main()
```

`.gitignore` — append:
```
# Benchmark checkouts (built by evals/benchmark/build.py)
evals/benchmark/.cache/
```

`src/moses/normalisation.py` — add to the imports
```python
import json
from functools import lru_cache
from importlib import resources
```
and append:
```python
@lru_cache(maxsize=1)
def load_benchmark() -> dict:
    """The shipped Benchmark quantile table. Empty before one has been built,
    in which case every score falls back to the linear mapping."""
    table = resources.files("moses.data") / "benchmark.json"
    if not table.is_file():
        return {"tablets": {}, "commandments": {}}
    return json.loads(table.read_text(encoding="utf-8"))
```

`src/moses/tablets.py` — change the normalisation import to `from .normalisation import load_benchmark, score_from_share`. In `judge_tablets`, add `benchmark = load_benchmark()` as the first line; add a score to each Commandment row by replacing the `rows.append({...})` dict with
```python
                {
                    "number": number,
                    "status": status,
                    "flagged_share": None if share is None else round(share, 4),
                    "score": None
                    if share is None
                    else round(score_from_share(share, benchmark["commandments"].get(str(number), ())), 2),
                    "violation_count": len(found),
                }
```
and replace `result.score = score_from_share(share)` with
```python
                result.score = score_from_share(share, benchmark["tablets"].get(tablet.name, ()))
```

Build the table (needs network; about three minutes, most of it django):
Run: `PYTHONPATH=src:. .venv/bin/python -m evals.benchmark.build`
Expected: five `name: {'Complexity': …}` lines, then `wrote …/metrics.json and …/benchmark.json`.

**Step 4: Run tests to verify they pass**
Run: `.venv/bin/python -m pytest tests -q`
Expected: PASS. `test_verdict_carries_the_complexity_tablet` still holds: its fixture's share is strictly between 0 and 1.

Then: `PYTHONPATH=src .venv/bin/python -m moses judge src/moses`
Expected: the Complexity row now shows a Benchmark-relative score.

**Step 5: Commit**
```bash
git add evals/benchmark/__init__.py evals/benchmark/repos.toml evals/benchmark/build.py evals/benchmark/metrics.json src/moses/data/benchmark.json src/moses/normalisation.py src/moses/tablets.py .gitignore tests/unit/test_benchmark_build.py
git commit -m "feat(benchmark): seed Benchmark and Benchmark-relative Tablet scores"
```

### Task 14: ValiditySuite v0 and the baseline report ✅ `c9439da` (baseline: Beats size PASS 0.96 vs 0.88, Helper-split PASS, Reformat invariance FAIL 0.035, Spread REPORTED — see `evals/validity/report.md`)
**Depends on:** Task 13

**Files:**
- Create: `evals/validity/checks.py`, `evals/validity/__main__.py`
- Create (generated): `evals/validity/report.md`
- Test: `tests/unit/test_validity.py`

Three checks now: beats-size on the AoC tiers, helper-split invariance, reformat invariance. Spread is reported from the seed Benchmark. The suite reports; it does not gate until the Score is flipped.

**Step 1: Write the failing test** — `tests/unit/test_validity.py`:
```python
"""The ValiditySuite's own machinery: a wrong accuracy function or a transform
that changes the program would make every later finding meaningless."""

from __future__ import annotations

import ast

from evals.validity.checks import (
    CheckResult,
    helper_split,
    pairwise_accuracy,
    reformatted,
    render_report,
    tier_pairs,
)


def test_pairwise_accuracy_counts_correctly_ordered_pairs():
    assert pairwise_accuracy([(90.0, 40.0), (70.0, 80.0), (60.0, 10.0), (50.0, 50.0)]) == 0.625
    assert pairwise_accuracy([]) is None


def test_pairs_with_a_missing_measure_count_as_ties():
    assert pairwise_accuracy([(None, 40.0), (90.0, 40.0)]) == 0.75


def test_tier_pairs_need_both_tiers(tmp_path):
    for question, names in {"q1": ["synth_clean.py", "synth_primitive.py"], "q2": ["synth_clean.py"]}.items():
        (tmp_path / question).mkdir()
        for name in names:
            (tmp_path / question / name).write_text("x = 1\n", encoding="utf-8")
    assert [(a.parent.name, b.name) for a, b in tier_pairs(tmp_path)] == [("q1", "synth_primitive.py")]


def test_reformatting_keeps_the_program():
    source = "def f(a,\n      b):\n\n    # why\n    return (a +\n            b)\n"
    assert ast.dump(ast.parse(reformatted(source))) == ast.dump(ast.parse(source))
    assert reformatted(source) != source


def test_helper_split_invariance_holds():
    result = helper_split()
    assert result.passed is True, result.summary


def test_report_has_a_line_per_check():
    report = render_report([
        CheckResult("Beats size", False, "0.50 vs 0.58"),
        CheckResult("Spread", None, "seed Benchmark", rows=[("#12", "5 of 5")]),
    ])
    assert "| Beats size | FAIL | 0.50 vs 0.58 |" in report
    assert "| Spread | REPORTED | seed Benchmark |" in report
    assert "#12" in report
```

**Step 2: Run test to verify it fails**
Run: `.venv/bin/python -m pytest tests/unit/test_validity.py -q`
Expected: FAIL — `ModuleNotFoundError: No module named 'evals.validity.checks'`.

**Step 3: Write minimal implementation**

`evals/validity/checks.py`:
```python
"""ValiditySuite checks. Each returns a CheckResult; none of them raises on a
failed criterion — the suite reports first and gates later."""

from __future__ import annotations

import ast
import json
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable

from moses.engine import run

HERE = Path(__file__).parent
CORPUS = HERE.parent / "corpus"
BENCHMARK_METRICS = HERE.parent / "benchmark" / "metrics.json"
HELPER_SPLIT = HERE / "fixtures" / "helper_split"
TOLERANCE = 0.01
MIN_REPOSITORIES_TO_GATE_SPREAD = 20


@dataclass(frozen=True)
class CheckResult:
    name: str
    passed: bool | None  # None: reported, not gated
    summary: str
    rows: list[tuple[str, ...]] = field(default_factory=list)

    @property
    def status(self) -> str:
        return {True: "PASS", False: "FAIL", None: "REPORTED"}[self.passed]


def pairwise_accuracy(pairs: Iterable[tuple[float | None, float | None]]) -> float | None:
    """Share of (better, worse) pairs a measure orders correctly. A tie, or a
    pair the measure could not score, counts half."""
    pairs = list(pairs)
    if not pairs:
        return None
    credit = 0.0
    for better, worse in pairs:
        if better is None or worse is None or better == worse:
            credit += 0.5
        elif better > worse:
            credit += 1.0
    return credit / len(pairs)


def tier_pairs(corpus: Path = CORPUS) -> list[tuple[Path, Path]]:
    """(clean, primitive) solutions for every question that has both tiers."""
    pairs = []
    for question in sorted(p for p in corpus.iterdir() if p.is_dir()):
        clean, primitive = question / "synth_clean.py", question / "synth_primitive.py"
        if clean.exists() and primitive.exists():
            pairs.append((clean, primitive))
    return pairs


def _tablet_mean(verdict) -> float | None:
    scores = [t.score for t in verdict.tablets if t.score is not None]
    return sum(scores) / len(scores) if scores else None


def beats_size(corpus: Path = CORPUS) -> CheckResult:
    """On pairs whose order is known by construction, the Score must order more
    of them correctly than code size alone does."""
    verdicts = [(run(clean), run(primitive)) for clean, primitive in tier_pairs(corpus)]
    measures = {
        "Score (v2)": lambda v: v.score,
        "Tablets (v3 preview)": _tablet_mean,
        "fewer LOC is better": lambda v: -v.overview["non_blank_loc"],
        "more LOC is better": lambda v: v.overview["non_blank_loc"],
    }
    accuracy = {
        name: pairwise_accuracy((measure(c), measure(p)) for c, p in verdicts)
        for name, measure in measures.items()
    }
    size = max(accuracy["fewer LOC is better"], accuracy["more LOC is better"])
    preview = accuracy["Tablets (v3 preview)"]
    unscored = sum(1 for c, p in verdicts if _tablet_mean(c) is None or _tablet_mean(p) is None)
    return CheckResult(
        "Beats size",
        preview > size,
        f"Tablets {preview:.2f} vs best size baseline {size:.2f} on {len(verdicts)} pairs "
        f"({unscored} with an unmeasured Tablet)",
        rows=[(name, f"{value:.2f}") for name, value in accuracy.items()],
    )


def _complexity_share(path: Path) -> float | None:
    for tablet in run(path).tablets:
        if tablet.name == "Complexity":
            return tablet.flagged_share
    return None


def helper_split(fixtures: Path = HELPER_SPLIT) -> CheckResult:
    """Extracting single-use private helpers must not improve Complexity."""
    before = _complexity_share(fixtures / "before.py")
    after = _complexity_share(fixtures / "after.py")
    return CheckResult(
        "Helper-split invariance",
        after >= before - TOLERANCE,
        f"Complexity FlaggedShare {before:.3f} before, {after:.3f} after the split",
    )


def reformatted(source: str) -> str:
    """The same program as the formatter-free canonical text of its AST."""
    return ast.unparse(ast.parse(source)) + "\n"


def _shares(path: Path) -> dict[str, float]:
    return {t.name: t.flagged_share for t in run(path).tablets if t.flagged_share is not None}


def reformat_invariance(corpus: Path = CORPUS) -> CheckResult:
    """Reformatting must leave every FlaggedShare within the tolerance."""
    worst = (0.0, "", "")
    files = [path for pair in tier_pairs(corpus) for path in pair]
    with tempfile.TemporaryDirectory() as scratch:
        for index, path in enumerate(files):
            copy = Path(scratch) / f"{index}_{path.name}"
            copy.write_text(reformatted(path.read_text(encoding="utf-8")), encoding="utf-8")
            original, changed = _shares(path), _shares(copy)
            for name in original.keys() & changed.keys():
                gap = abs(original[name] - changed[name])
                if gap > worst[0]:
                    worst = (gap, f"{path.parent.name}/{path.name}", name)
    gap, where, tablet = worst
    detail = f" ({tablet} in {where})" if where else ""
    return CheckResult(
        "Reformat invariance",
        gap <= TOLERANCE,
        f"largest FlaggedShare change {gap:.3f}{detail} over {len(files)} files",
    )


def spread(metrics_file: Path = BENCHMARK_METRICS) -> CheckResult:
    """A Commandment that fires almost nowhere or almost everywhere carries no
    information. Gated once the Benchmark is large enough to say so."""
    if not metrics_file.exists():
        return CheckResult("Spread", None, "no Benchmark metrics yet")
    metrics = json.loads(metrics_file.read_text(encoding="utf-8"))
    numbers = sorted({n for entry in metrics for n in entry["commandments"]}, key=int)
    rows, outside = [], []
    for number in numbers:
        shares = [entry["commandments"].get(number, 0.0) for entry in metrics]
        firing = sum(1 for share in shares if share > 0)
        rate = firing / len(metrics)
        rows.append((f"#{number}", f"fires in {firing} of {len(metrics)}", f"max share {max(shares):.3f}"))
        if not 0.05 <= rate <= 0.95:
            outside.append(f"#{number}")
    gated = len(metrics) >= MIN_REPOSITORIES_TO_GATE_SPREAD
    summary = f"{len(metrics)} repositories; outside 5–95%: {', '.join(outside) or 'none'}"
    return CheckResult("Spread", (not outside) if gated else None, summary, rows=rows)


ALL_CHECKS = (beats_size, helper_split, reformat_invariance, spread)


def render_report(results: list[CheckResult]) -> str:
    lines = [
        "# ValiditySuite report",
        "",
        "Generated by `python -m evals.validity`. PASS and FAIL are gated criteria;",
        "REPORTED ones are informational until the Benchmark is complete.",
        "",
        "| Criterion | Status | Summary |",
        "|---|---|---|",
    ]
    lines += [f"| {r.name} | {r.status} | {r.summary} |" for r in results]
    for r in results:
        if r.rows:
            lines += ["", f"## {r.name}", ""]
            lines += ["| " + " | ".join(row) + " |" for row in r.rows]
    return "\n".join(lines) + "\n"
```

`evals/validity/__main__.py`:
```python
"""``python -m evals.validity [--strict]`` — run the suite, write report.md."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .checks import ALL_CHECKS, render_report

REPORT = Path(__file__).parent / "report.md"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--strict", action="store_true", help="exit 1 if any criterion fails")
    args = parser.parse_args(argv)
    results = [check() for check in ALL_CHECKS]
    REPORT.write_text(render_report(results), encoding="utf-8")
    for r in results:
        print(f"{r.status:9s} {r.name}: {r.summary}")
    failed = any(r.passed is False for r in results)
    return 1 if args.strict and failed else 0


if __name__ == "__main__":
    sys.exit(main())
```
The detail tables in `render_report` have no header row; add one line `| | | |`-style header only if the rendered Markdown needs it — check `report.md` after the first run and fix the renderer, with a test, if tables do not render.

**Step 4: Run tests, then the suite**
Run: `.venv/bin/python -m pytest tests -q`
Expected: PASS

Run: `PYTHONPATH=src:. .venv/bin/python -m evals.validity`
Expected: four lines, one per criterion, and `evals/validity/report.md` written. Helper-split invariance must be PASS. Beats size and Reformat invariance may FAIL: with one Tablet migrated that is the recorded starting point, not a defect to fix in this plan. Do not tune anything to turn a line green.

**Step 5: Commit**
```bash
git add evals/validity/checks.py evals/validity/__main__.py evals/validity/report.md tests/unit/test_validity.py
git commit -m "feat(validity): ValiditySuite v0 and the baseline report"
```

---

## Findings for the later plans

Measured while building this plan; each changes what a later plan must do.

- **The Complexity Tablet is close to saturated under the provisional
  Budgets.** The five seed repositories have 77–88% of their function mass
  flagged (flask 0.771, requests 0.799, httpx 0.813, django 0.834, fastapi
  0.877; Moses itself 0.85). A range of 0.11 means the scale reflects the
  Budgets, not the code: one point of FlaggedShare is worth 5–17 points of
  score inside the range and almost nothing outside it. The single rules spread
  far better (#11 0.20–0.65, #12 0.42–0.74, #13 0.10–0.42, #14 0.24–0.61,
  #31 0.27–0.67); the union of five overlapping rules is what compresses.
  Plan 3 must set each Budget from the pooled per-function distribution of the
  Benchmark (a starting point: the 80th–90th percentile) so that the median
  repository lands mid-scale, and `build.py` must then persist per-function
  values so Budgets can be re-derived without re-judging. The ValiditySuite's
  Spread check names any Tablet whose Benchmark range is under 0.20.
- **Folding makes #12's Budget of 10 stricter than it was.** On Moses, 24% of
  folded functions are at or over 10, against 20% of functions judged alone;
  among the 51 functions that have helpers it is 82%. The Budget for a folded
  function is a plan 3 question, answered from the Benchmark.
- **#31's class-wide Span** flags every method of an over-budget class,
  trivial ones included; on four of the five seed repositories it is the rule
  with the largest share. Plan 2 or 3 should decide whether #31 belongs in a
  by-mass Tablet with a whole-class Span.
- **#11 can still be improved by splitting into helpers**; only #12 folds.
  Whether #11 should judge the folded length is open.
- **Folding can be evaded** by making a helper public, giving it a second entry
  point, or moving it to another module (`docs/lessons.md`). Cross-module
  folding needs the `CodeIndex` of plan 4.
- **Reformat invariance fails (largest change 0.035, 12 of 48 files over the
  0.01 tolerance).** No detection changes; the weights do. Function mass is
  `CC·√SLOC` over physical lines, and re-wrapping changes the line count
  (2023_q1 `synth_clean.py`: 52 → 38 non-blank lines). Plan 2 must either make
  mass formatting-independent (statements instead of lines) or accept a wider
  tolerance and say why. The transform also drops comments, so the check
  measures a little more than re-wrapping.
- **Beats size passes by two pairs in 24** (0.96 against 0.88 for "more lines
  is better"), equal to the v2 Score. With the seed Benchmark the Tablet score
  is almost two-valued on small files; the ordering is carried by the raw
  FlaggedShare. Read it as "not worse than size" until more Tablets exist.
- **The Spread criterion "fires in 5–95% of repositories" cannot fail a
  share-based rule sensibly**: every Complexity rule fires somewhere in every
  sizeable repository. Plan 3 should restate it on the width of each rule's
  FlaggedShare across the Benchmark, as the check already does for Tablets.
- **The five detectors do not share one flagging rule yet.** Each flags what
  its v2 `evaluate` lists: #11 above `violation_threshold` (50 lines), #12 at
  or above 10, #13 at or above 4 parameters, #14 at or above depth 3, #31
  above `floor` (20). The `*_budget` fields are v2 curve parameters, not
  Budgets. Plan 3 names one field per rule as its Budget and one comparison.
- **v2 and the preview measure #14 and #31 differently**, by design until the
  flip: `evaluate` uses `_max_depth` (an `elif` is a level) and radon;
  `detect` uses `nesting_depth` and `_complexity.cyclomatic`.
- **The preview costs about 40% of run time** (3.5 s to 4.9 s on Moses): every
  detector parses and walks the files again. The `CodeIndex` of plan 4 removes
  it; until then it is the price of the strangler.
- **The preview's JSON is not yet the spec's Verdict**: each Tablet carries
  rows per Commandment where the spec has numbers and a separate list. Plan 3
  settles the shape with `schema_version` 2.
- **`_complexity.py` holds five things.** When plan 2 adds primitives, move
  the fold code (about 130 lines, used only by #12) to its own module.
- **The Loop on a foreign repository** now refuses a subdirectory target in
  worktree mode and keeps the target's modules off its own import path. It
  still accepts changes without running the target's tests.
- **Five repositories are a pipeline proof, not a scale.** Each one is a
  quarter of the rank range; adding a sixth moves every score by 10–20 points.

## Roadmap — plans 2 to 5

Written one at a time, each when the plan before it has produced its inputs.

| Plan | Scope | Needs |
|---|---|---|
| 2. Remaining Tablets | `detect` for Duplication (#16 rebuilt as AST clone detection, #3, #4, #17), ErrorHandling (#18 broadened, #6 reworked, new #32), ModuleDesign (idiom exemptions, module-qualified class matching, #8 source roots), Clarity (mean-based rules to per-unit Budgets), Hygiene (#7 fixes, new #33 and #34), Tests (#26 as "module no test imports"). Injection and idiom checks join the ValiditySuite with each Tablet. | Plan 1's report: which criteria fail, and whether module-level script code needs its own FunctionMass. |
| 3. Benchmark and the flip | 60–100 pinned repositories weighted to services; Budgets proposed from the pooled distribution; staleness signature; Score = mean of Tablets; schema version 2; remove `evaluate`, Weights, γ, `calibrate.py`; update reports, the Loop readers and Dashboard, `commandments.md`, README; `scb-check` convergence; ValiditySuite gated. | Every Tablet migrated. Permission to run `scb-check`. |
| 4. The primitive | `moses.judge` / `moses.compare` / `Delta`; `moses compare` CLI and `--fail-under`; `[tool.moses]` discovery with unknown-key errors; Suppressions and `strict_score`; git-aware file discovery, generated-file and migration excludes, `skipped_files`; `CodeIndex` and the django-under-60-s target. | Fingerprints (plan 1). Can start in parallel with plan 2. |
| 5. Pilot guide | Install from git, judge an unfamiliar open-source service, read the report, configure, compare before and after; a script that regenerates every output in the guide; an end-to-end test on a service-shaped fixture; LICENSE and package metadata. | Plans 3 and 4. |

## Review
- [x] Code review requested — per task, and one review of the whole range `77da84e..80f5232`
- [x] All feedback addressed — fixes committed per review; what was deferred is under "Findings for the later plans"
- [x] Final verification passed — at `d0f2be3`: 500 passed, 1 skipped; v2 Verdicts identical to `77da84e` on seven trees; the Benchmark table and the ValiditySuite report regenerate byte-identical
