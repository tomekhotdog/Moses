"""End to end on a service-shaped project, through the command line, as a CI
job runs Moses: judge the main branch, change the code, judge again, compare.

`tests/fixtures/service` is a small bookshop service shaped like a FastAPI
app without FastAPI: an app factory, a `routers/` package, a repository
layer, settings, a domain model, its own asserting tests, and a
`pyproject.toml` declaring `[tool.moses]` (`tests`, an `exclude`, one rule
override). `bookshop/` has no `__init__.py`: a namespace package, as many
services lay out their app, imported by its tests as `bookshop.orders`. A copy is made a git repository, so files
are discovered as in a real checkout, and taken through one journey:

1. judged as it is;
2. given a swallowed failure and a Clone, and judged again;
3. given a suppression of the swallowed failure, and judged again;
4. judged under a changed configuration.

Each test below reads one step of that journey.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

import pytest
from click.testing import CliRunner

from moses import Verdict
from moses.cli import main

FIXTURE = Path(__file__).parents[1] / "fixtures" / "service"

# The user's own git configuration (a global excludes file, hooks, signing)
# must not decide what this test discovers or whether it can commit.
GIT_ENV = {"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}

# The cancel loop learns to swallow a failure (#18): a book removed from the
# catalogue while an order for it was open would make cancelling fail.
SWALLOW = (
    "        for line in order.lines:\n"
    "            self._books.put_back(line.isbn, line.quantity)\n",
    "        for line in order.lines:\n"
    "            try:\n"
    "                self._books.put_back(line.isbn, line.quantity)\n"
    "            except Exception:\n"
    "                pass\n",
)

# A quote is written by copying the checks and lookups of `place` (#16).
QUOTE = (
    "    def cancel(self",
    "    def quote(self, lines: list[OrderLine], member: bool) -> Decimal:\n"
    '        """What ``lines`` would cost, without placing the order."""\n'
    "        if not lines:\n"
    '            raise InvalidOrder("an order needs at least one line")\n'
    "        if len(lines) > self._settings.max_order_lines:\n"
    '            raise InvalidOrder(f"at most {self._settings.max_order_lines} lines per order")\n'
    "        books = {line.isbn: self._books.get(line.isbn) for line in lines}\n"
    "        discount = self._settings.member_discount_percent if member else 0\n"
    "        return order_total(lines, books, discount)\n"
    "\n"
    "    def cancel(self",
)
DECIMAL = ("from dataclasses import replace\n", "from dataclasses import replace\nfrom decimal import Decimal\n")

SUPPRESS = ("            except Exception:\n", "            except Exception:  # moses: ignore[C18]\n")

DISABLE = ('exclude = ["scripts"]\n', 'exclude = ["scripts"]\ndisable = [10]\n')

NEW_IN_STEP_2 = [
    (16, "clone", "OrderDesk.place"),
    (16, "clone", "OrderDesk.quote"),
    (18, "empty_handler", "OrderDesk.cancel"),
]


@dataclass
class Journey:
    root: Path
    verdicts: dict[int, dict] = field(default_factory=dict)
    paths: dict[int, Path] = field(default_factory=dict)
    judged: dict[int, object] = field(default_factory=dict)  # CliRunner results
    gated: tuple = ()  # step 1 judged with --fail-under just above its Score, and at it

    def judge(self, step: int) -> None:
        self.paths[step] = self.root.parent / f"step{step}.json"
        self.judged[step] = _moses("judge", self.root, "--quiet", "--json", self.paths[step])
        self.verdicts[step] = json.loads(self.paths[step].read_text())

    def compare(self, before: int, after: int, *options):
        return _moses("compare", self.paths[before], self.paths[after], *options)


def _moses(*args):
    return CliRunner().invoke(main, [str(arg) for arg in args])


def _git(repo: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-c", "core.hooksPath=/dev/null", *args],
        cwd=repo,
        check=True,
        capture_output=True,
        env=os.environ | GIT_ENV,
    )


def _edit(path: Path, change: tuple[str, str]) -> None:
    old, new = change
    text = path.read_text(encoding="utf-8")
    assert text.count(old) == 1, f"{path.name}: the edit no longer applies: {old!r}"
    path.write_text(text.replace(old, new), encoding="utf-8")


@pytest.fixture(scope="module")
def journey(tmp_path_factory) -> Journey:
    root = tmp_path_factory.mktemp("e2e") / "service"
    shutil.copytree(FIXTURE, root, ignore=shutil.ignore_patterns("__pycache__"))
    with pytest.MonkeyPatch.context() as env:
        for name, value in GIT_ENV.items():
            env.setenv(name, value)
        _git(root, "init", "-q")
        _git(root, "config", "user.name", "Moses Tests")
        _git(root, "config", "user.email", "tests@moses.invalid")
        _git(root, "add", ".")
        _git(root, "commit", "-q", "-m", "the service as it is")

        trip = Journey(root)
        trip.judge(1)
        score = trip.verdicts[1]["score"]
        trip.gated = tuple(
            _moses("judge", root, "--quiet", "--fail-under", f"{threshold:.2f}")
            for threshold in (score + 0.01, score)
        )
        orders = root / "bookshop" / "orders.py"
        for change in (SWALLOW, QUOTE, DECIMAL):
            _edit(orders, change)
        trip.judge(2)
        _edit(orders, SUPPRESS)
        trip.judge(3)
        _edit(root / "pyproject.toml", DISABLE)
        trip.judge(4)
        yield trip


def _keys(violations: list[dict]) -> list[tuple]:
    return sorted((v["commandment"], v["reason"], v["symbol"]) for v in violations)


def _worse(delta: dict) -> set[str]:
    """The Tablets a Delta's JSON shows worse: the score fell and ``flagged``
    rose, both at two decimals; the score alone when ``flagged`` is missing."""

    def fell(m: dict) -> bool:
        return m["change"] is not None and round(m["after"], 2) < round(m["before"], 2)

    def rose(m: dict) -> bool:
        return m["change"] is not None and round(m["after"], 2) > round(m["before"], 2)

    return {
        t["name"]
        for t in delta["tablets"]
        if fell(t["score"]) and (t["flagged"]["change"] is None or rose(t["flagged"]))
    }


def _delta(journey: Journey, before: int, after: int, *options) -> tuple:
    out = journey.root.parent / f"delta{before}{after}.json"
    result = journey.compare(before, after, "--json", out, *options)
    return result, (json.loads(out.read_text()) if out.exists() else None)


# --- 1. the service as it is -------------------------------------------------------


def test_the_service_is_judged_in_git_under_its_own_configuration(journey):
    verdict = journey.verdicts[1]
    assert journey.judged[1].exit_code == 0
    assert verdict["meta"]["discovery"]["method"] == "git"
    assert verdict["meta"]["config"]["file"] == "pyproject.toml" and verdict["meta"]["config"]["sha256"]
    # A clean service reads as one: a regression in a detector that floods
    # ordinary service code with Violations shows here first.
    assert verdict["score"] >= 65, verdict["score"]


def test_the_declared_tests_are_the_tests_and_speak_for_every_module(journey):
    # `tests = ["tests"]`: the six files under tests/ are the tests, and every
    # module they import is credited. `bookshop/` is a namespace package: its
    # modules must be known by the names the tests import (`bookshop.orders`),
    # or every one is untested and the Tablet scores 0.
    verdict = journey.verdicts[1]
    tests = next(t for t in verdict["tablets"] if t["name"] == "Tests")
    assert verdict["overview"]["test_file_count"] == len(list((FIXTURE / "tests").glob("*.py")))
    assert tests["status"] == "measured" and tests["flagged_share"] == 0
    judged_routers = {v["file"] for v in verdict["violations"] if v["file"].startswith("bookshop/routers/")}
    assert judged_routers == {"bookshop/routers/books.py", "bookshop/routers/orders.py"}
    assert not any(v["file"].startswith("tests/") for v in verdict["violations"] if v["commandment"] != 26)


def test_the_exclude_and_the_rule_override_are_followed(journey):
    verdict = journey.verdicts[1]
    # scripts/seed.py swallows a failure, but `exclude = ["scripts"]` leaves it out.
    assert verdict["overview"]["excluded_file_count"] == 1
    assert not any(v["file"].startswith("scripts/") for v in verdict["violations"])
    # `[tool.moses.rules.C25] allowed` includes 100: a percentage is not magic.
    assert not any(v["commandment"] == 25 and v["file"] == "bookshop/pricing.py" for v in verdict["violations"])


def test_fail_under_just_above_the_score_fails_the_build(journey):
    score = journey.verdicts[1]["score"]
    above, at = journey.gated
    assert above.exit_code == 1, above.output
    assert f"Score {score:.2f} is under --fail-under {score + 0.01:.2f}" in above.output
    assert at.exit_code == 0, at.output  # the threshold itself passes


# --- 2. a swallowed failure and a Clone ------------------------------------------------


def test_compare_names_exactly_the_new_violations_and_the_worse_tablets(journey):
    result, delta = _delta(journey, 1, 2)
    assert result.exit_code == 1, result.output
    assert delta["comparable"] and delta["fixed"] == []
    assert _keys(delta["new"]) == NEW_IN_STEP_2
    assert _worse(delta) == {"Duplication", "ErrorHandling"}
    assert "New: 3" in result.output
    assert "#18 empty_handler bookshop/orders.py" in result.output


# --- 3. the swallowed failure suppressed --------------------------------------------------


def test_a_suppression_lifts_the_score_but_not_the_strict_score(journey):
    before, after = journey.verdicts[2], journey.verdicts[3]
    assert after["score"] > before["score"]
    assert after["strict_score"] == before["strict_score"]
    # The suppressed Violation stays in the Verdict, flagged.
    suppressed = [v for v in after["violations"] if v["suppressed"]]
    assert _keys(suppressed) == [(18, "empty_handler", "OrderDesk.cancel")]


def test_compare_reports_a_suppression_as_suppressed_never_as_fixed(journey):
    result, delta = _delta(journey, 2, 3)
    assert delta["fixed"] == [] and delta["new"] == []
    assert _keys(delta["suppressed"]) == [(18, "empty_handler", "OrderDesk.cancel")]
    assert delta["strict_score"]["change"] == 0
    assert "Newly suppressed: 1" in result.output and "Fixed: 0" in result.output
    assert result.exit_code == 0  # nothing got worse; the strict Score says nothing got better


# --- 4. a changed configuration ----------------------------------------------------------


def test_verdicts_under_different_configurations_are_refused_unless_forced(journey):
    refused, delta = _delta(journey, 3, 4)
    assert refused.exit_code == 2 and delta is None
    assert "configuration (sha256 of [tool.moses]) differs" in refused.output
    assert "enabled Commandments differ: -#10" in refused.output
    forced, delta = _delta(journey, 3, 4, "--force")
    assert forced.exit_code == 0, forced.output
    assert "NOT COMPARABLE" in forced.output
    # Why it is refused: disabling a rule "fixes" its Violations.
    assert {v["commandment"] for v in delta["fixed"]} == {10}


# --- 5. a saved Verdict ----------------------------------------------------------------------


def test_a_saved_verdict_reads_back_as_it_was_written(journey):
    saved = journey.verdicts[1]
    assert Verdict.from_dict(saved).to_dict() == saved


# --- the fixture itself -------------------------------------------------------------------------


def test_the_services_own_tests_pass(tmp_path):
    # The Tests Tablet credits asserting tests; these are real ones, and they pass.
    copy = tmp_path / "service"
    shutil.copytree(FIXTURE, copy, ignore=shutil.ignore_patterns("__pycache__"))
    done = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"],
        cwd=copy,
        capture_output=True,
        text=True,
        env=os.environ | {"PYTHONDONTWRITEBYTECODE": "1"},
    )
    assert done.returncode == 0, done.stdout + done.stderr
