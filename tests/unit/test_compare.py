"""``moses.judge`` and ``moses.compare``: the library surface every gate is
built on. A Delta must say what a change did (new, fixed and persisting
Violations, by Fingerprint; how each Tablet moved) and must refuse to be
trusted when the two Verdicts were not measured the same way."""

from __future__ import annotations

import json
import textwrap

import pytest

import moses
from moses import Config, Delta, Verdict, compare, judge

PRICE = """\
def price(amount):
    rate = amount * 1.17
    return rate + 42
"""

SWALLOWED = """\


def load(path):
    try:
        return open(path).read()
    except Exception:
        pass
"""

# A clean function: inserted above the others, it shifts their lines.
GREETING = """\
def greeting(name: str) -> str:
    return "hello " + name


"""


def _judge(root, source: str, config: Config | None = None) -> Verdict:
    (root / "pkg").mkdir(parents=True, exist_ok=True)
    (root / "pkg" / "a.py").write_text(textwrap.dedent(source), encoding="utf-8")
    return judge(root, config)


def _keys(violations) -> list[tuple]:
    return sorted((v.commandment, v.reason, v.symbol) for v in violations)


def _tablet(delta: Delta, name: str):
    return next(t for t in delta.tablets if t.name == name)


# --- the library surface -----------------------------------------------------


def test_the_package_exports_the_primitive():
    assert set(moses.__all__) >= {"judge", "compare", "Config", "Verdict", "Delta"}


def test_judge_discovers_the_projects_configuration_unless_given_one(tmp_path):
    # A library caller gets what `moses judge` gets: the project's own
    # [tool.moses], found upward from the path. An explicit Config wins.
    (tmp_path / "moses.toml").write_text("disable = [25]\n")
    discovered = _judge(tmp_path, PRICE)
    assert 25 not in {row["number"] for row in discovered.commandments}
    given = judge(tmp_path, Config())
    assert 25 in {row["number"] for row in given.commandments}


def test_a_saved_verdict_reads_back_as_it_was_written(tmp_path):
    verdict = _judge(tmp_path, PRICE + SWALLOWED.replace("Exception:", "Exception:  # moses: ignore[C18]"))
    assert any(v.suppressed for v in verdict.violations)
    saved = json.loads(json.dumps(verdict.to_dict()))
    assert Verdict.from_dict(saved).to_dict() == saved
    assert Verdict.from_dict(verdict.to_dict()).to_dict() == verdict.to_dict()


def test_a_verdict_of_another_schema_is_refused_by_name():
    with pytest.raises(ValueError, match="schema_version 1"):
        Verdict.from_dict({"schema_version": 1, "score": 50.0})


# --- Fingerprints across an edit ------------------------------------------------


def test_code_inserted_above_creates_no_new_violation(tmp_path):
    before = _judge(tmp_path, PRICE + SWALLOWED)
    after = _judge(tmp_path, GREETING + PRICE + SWALLOWED)
    delta = compare(before, after)
    assert delta.fixed == []
    assert {v.symbol for v in delta.new} <= {"greeting"}  # only the inserted code's own
    assert _keys(delta.persisting) == _keys(before.violations)


def test_two_identical_violations_stay_distinct_and_an_unrelated_edit_does_not_swap_them(tmp_path):
    before = _judge(tmp_path, PRICE + SWALLOWED)
    magic = sorted((v for v in before.violations if v.commandment == 25), key=lambda v: v.line)
    assert len(magic) == 2 and magic[0].fingerprint != magic[1].fingerprint
    after = _judge(tmp_path, GREETING + PRICE + SWALLOWED.replace("open(path)", "open(path, 'rb')"))
    shifted = {v.fingerprint: v.line for v in after.violations if v.commandment == 25}
    shift = GREETING.count("\n")
    assert shifted == {v.fingerprint: v.line + shift for v in magic}


# --- Moves: a Violation that changed place, not kind ---------------------------

# Iteration 2 of the Loop: two empty handlers in one function became one in a
# helper the function calls twice. One handler is gone; the other moved.
STOP_TWICE = """\
import os
import signal


def loop_stop(pid: int) -> None:
    try:
        os.killpg(pid, signal.SIGTERM)
    except OSError:
        pass
    try:
        os.killpg(pid, signal.SIGKILL)
    except OSError:
        pass
"""

STOP_THROUGH_A_HELPER = """\
import os
import signal


def _signal_group(pid: int, sig: int) -> None:
    try:
        os.killpg(pid, sig)
    except OSError:
        pass


def loop_stop(pid: int) -> None:
    _signal_group(pid, signal.SIGTERM)
    _signal_group(pid, signal.SIGKILL)
"""

# A function with too many parameters: a Violation of another kind than #18.
CONFIGURE = """\


def configure(host, port, user, password, timeout, retries, verbose):
    return (host, port, user, password, timeout, retries, verbose)
"""


def _judge_tree(root, files: dict[str, str]) -> Verdict:
    """The tree ``root/pkg`` holding exactly ``files`` (name -> source), judged."""
    package = root / "pkg"
    package.mkdir(parents=True, exist_ok=True)
    for stale in package.glob("*.py"):
        stale.unlink()
    for name, source in files.items():
        (package / name).write_text(textwrap.dedent(source), encoding="utf-8")
    return judge(root)


def _moves(delta: Delta) -> list[tuple]:
    return sorted(
        ((b.commandment, b.reason, b.file, b.symbol), (a.file, a.symbol)) for b, a in delta.moved
    )


def test_a_handler_moved_into_a_helper_is_a_move_not_a_new_violation(tmp_path):
    # The refactor removed one empty handler and moved the other: nothing got
    # worse. Read by Fingerprint alone, the moved handler is "new" under the
    # helper's name, and a gate would fail a change that made the code better.
    before = _judge_tree(tmp_path, {"a.py": STOP_TWICE})
    after = _judge_tree(tmp_path, {"a.py": STOP_THROUGH_A_HELPER})
    delta = compare(before, after)
    assert _moves(delta) == [((18, "empty_handler", "pkg/a.py", "loop_stop"), ("pkg/a.py", "_signal_group"))]
    assert _keys(delta.fixed) == [(18, "empty_handler", "loop_stop")]
    assert delta.new == []
    assert not delta.regressed
    assert delta.to_dict()["moved"] == [{"before": b.to_dict(), "after": a.to_dict()} for b, a in delta.moved]
    assert "Moved: 1\n  #18 empty_handler pkg/a.py:8-9 (loop_stop) -> pkg/a.py:8-9 (_signal_group)\n" in delta.render()


def test_renaming_a_function_moves_its_violations(tmp_path):
    # A Fingerprint names the enclosing symbol, so a rename changes every
    # Fingerprint in the function; the smells are the same ones. They read as
    # moved: a rename is neither a fix nor a regression.
    before = _judge(tmp_path, PRICE + SWALLOWED)
    after = _judge(tmp_path, PRICE.replace("price", "cost") + SWALLOWED)
    delta = compare(before, after)
    renamed = sorted((v.commandment, v.reason, v.file, v.symbol) for v in before.violations if v.symbol == "price")
    assert renamed
    assert _moves(delta) == [(key, ("pkg/a.py", "cost")) for key in renamed]
    assert delta.new == [] and delta.fixed == []
    assert not delta.regressed


def test_a_function_moved_to_another_file_keeps_its_violations(tmp_path):
    # Moving code between modules changes the file every Fingerprint names.
    # The Violations came along with the code: none is fixed and none is new.
    before = _judge_tree(tmp_path, {"a.py": PRICE + SWALLOWED, "b.py": GREETING})
    after = _judge_tree(tmp_path, {"a.py": PRICE, "b.py": GREETING + SWALLOWED})
    delta = compare(before, after)
    carried = sorted((v.commandment, v.reason, v.file, v.symbol) for v in before.violations if v.symbol == "load")
    assert (18, "empty_handler", "pkg/a.py", "load") in carried
    assert _moves(delta) == [(key, ("pkg/b.py", "load")) for key in carried]
    assert delta.new == [] and delta.fixed == []
    assert not delta.regressed


def test_violations_of_different_kinds_never_pair(tmp_path):
    # Fixing an empty handler does not pay for a function with too many
    # parameters: a Move keeps the smell's kind, so this is one fixed, one new.
    before = _judge_tree(tmp_path, {"a.py": SWALLOWED, "b.py": GREETING})
    after = _judge_tree(tmp_path, {"a.py": SWALLOWED.replace("pass", "raise"), "b.py": GREETING + CONFIGURE})
    delta = compare(before, after)
    assert delta.moved == []
    assert (18, "empty_handler", "load") in _keys(delta.fixed)
    assert (13, "too_many_parameters", "configure") in _keys(delta.new)
    assert delta.regressed


def test_a_move_pays_for_one_violation_and_the_increase_stays_new(tmp_path):
    # One empty handler became two: one is the old one moved, the other is
    # one more of its kind than before, and that is a regression.
    before = _judge(tmp_path, SWALLOWED)
    after = _judge(tmp_path, SWALLOWED.replace("load", "read") + SWALLOWED.replace("load", "fetch"))
    delta = compare(before, after)
    handlers = [move for move in _moves(delta) if move[0][0] == 18]
    assert handlers == [((18, "empty_handler", "pkg/a.py", "load"), ("pkg/a.py", "read"))]
    assert [key for key in _keys(delta.new) if key[0] == 18] == [(18, "empty_handler", "fetch")]
    assert delta.fixed == []
    assert delta.regressed


def test_a_move_within_the_file_is_preferred_to_one_across_files(tmp_path):
    # A rename in b.py and a new handler in a.py: the handler that stayed in
    # its file is the one that moved, though a.py sorts first. Pairing across
    # files is the fallback, so a local refactor reads as local.
    before = _judge_tree(tmp_path, {"a.py": GREETING, "b.py": SWALLOWED})
    after = _judge_tree(
        tmp_path, {"a.py": GREETING + SWALLOWED.replace("load", "fetch"), "b.py": SWALLOWED.replace("load", "read")}
    )
    delta = compare(before, after)
    assert ((18, "empty_handler", "pkg/b.py", "load"), ("pkg/b.py", "read")) in _moves(delta)
    assert (18, "empty_handler", "fetch") in _keys(delta.new)


def test_a_violation_suppressed_where_it_moved_is_not_a_move(tmp_path):
    # Only counted Violations pair: moving a handler and suppressing it there
    # leaves the old one fixed and the new one suppressed, as the strict Score
    # sees it; a Move would hide the suppression.
    before = _judge(tmp_path, SWALLOWED)
    after = _judge(tmp_path, SWALLOWED.replace("load", "read").replace("Exception:", "Exception:  # moses: ignore[C18]"))
    delta = compare(before, after)
    assert all(b.commandment != 18 for b, _after in delta.moved)
    assert (18, "empty_handler", "load") in _keys(delta.fixed)
    assert _keys(delta.suppressed) == [(18, "empty_handler", "read")]


# --- what a change did --------------------------------------------------------


def test_a_new_swallowed_failure_is_new_and_error_handling_is_worse(tmp_path):
    before = _judge(tmp_path, PRICE)
    after = _judge(tmp_path, PRICE + SWALLOWED)
    delta = compare(before, after)
    assert delta.comparable, delta.reasons
    assert (18, "empty_handler", "load") in _keys(delta.new)
    assert delta.fixed == []
    error_handling = _tablet(delta, "ErrorHandling")
    assert error_handling.score.change < 0
    assert "ErrorHandling" in delta.worse_tablets
    assert delta.score.change < 0


def test_a_fixed_swallowed_failure_is_fixed(tmp_path):
    before = _judge(tmp_path, PRICE + SWALLOWED)
    after = _judge(tmp_path, PRICE + SWALLOWED.replace("pass", "raise"))
    delta = compare(before, after)
    assert (18, "empty_handler", "load") in _keys(delta.fixed)
    assert _tablet(delta, "ErrorHandling").score.change > 0


def test_suppressing_a_violation_is_not_fixing_it(tmp_path):
    # The Score rises, so a gate reading only the Score would pass; the
    # Delta names the Violation as suppressed, never as fixed, and the strict
    # Score does not move.
    before = _judge(tmp_path, PRICE + SWALLOWED)
    after = _judge(tmp_path, PRICE + SWALLOWED.replace("Exception:", "Exception:  # moses: ignore[C18]"))
    delta = compare(before, after)
    assert delta.fixed == [] and delta.new == []
    assert _keys(delta.suppressed) == [(18, "empty_handler", "load")]
    assert delta.score.change > 0 and delta.strict_score.change == 0


def test_a_share_diluted_by_added_code_shows_in_the_population(tmp_path):
    # The share fell, but nothing was fixed: the flagged statements stayed
    # and the population grew.
    before = _judge(tmp_path, PRICE + SWALLOWED)
    after = _judge(tmp_path, PRICE + SWALLOWED + "\n\n" + "".join(f"X{i} = 'x'\n" for i in range(20)))
    tablet = _tablet(compare(before, after), "ErrorHandling")
    assert tablet.flagged_share.change < 0
    assert tablet.flagged.change == 0
    assert tablet.population.change == 20


# --- comparability ------------------------------------------------------------


def _saved(verdict: Verdict) -> dict:
    return json.loads(json.dumps(verdict.to_dict()))


def test_verdicts_judged_alike_are_comparable(tmp_path):
    verdict = _judge(tmp_path, PRICE)
    delta = compare(verdict, _judge(tmp_path, PRICE))
    assert delta.comparable and delta.reasons == []
    assert delta.new == delta.fixed == [] and len(delta.persisting) == len(verdict.violations)


def test_a_changed_enabled_set_is_not_comparable(tmp_path):
    # Disabling a rule takes its Violations out: the "fixes" would be fake.
    before = _judge(tmp_path, PRICE)
    after = _judge(tmp_path, PRICE, Config(disabled={25}))
    delta = compare(before, after)
    assert not delta.comparable
    assert any("enabled Commandments" in reason and "#25" in reason for reason in delta.reasons)


def test_a_changed_benchmark_signature_is_not_comparable(tmp_path):
    before = _saved(_judge(tmp_path, PRICE))
    after = json.loads(json.dumps(before))
    after["meta"]["benchmark"]["signature"] = "0" * 64
    delta = compare(before, after)
    assert not delta.comparable
    assert any("Benchmark" in reason for reason in delta.reasons)


def test_a_changed_moses_version_is_not_comparable(tmp_path):
    before = _saved(_judge(tmp_path, PRICE))
    after = json.loads(json.dumps(before))
    after["meta"]["tool_version"] = "9.9.9"
    assert any("Moses version" in reason for reason in compare(before, after).reasons)


def test_a_changed_configuration_is_not_comparable(tmp_path):
    (tmp_path / "moses.toml").write_text("exclude = []\n")
    before = _judge(tmp_path, PRICE)
    (tmp_path / "moses.toml").write_text('exclude = ["scripts"]\n')
    delta = compare(before, _judge(tmp_path, PRICE))
    assert not delta.comparable
    assert any("configuration" in reason for reason in delta.reasons)


def test_a_different_judged_scope_is_not_comparable(tmp_path):
    (tmp_path / "moses.toml").write_text("")
    before = _judge(tmp_path, PRICE)
    after = judge(tmp_path / "pkg")
    assert before.meta["scope"] == "." and after.meta["scope"] == "pkg"
    delta = compare(before, after)
    assert not delta.comparable
    assert any("scope" in reason for reason in delta.reasons)


# --- saved Verdicts and rendering ------------------------------------------------


def test_comparing_saved_json_files_is_comparing_the_verdicts(tmp_path):
    before = _judge(tmp_path / "x", PRICE)
    after = _judge(tmp_path / "x", PRICE + SWALLOWED)
    (tmp_path / "before.json").write_text(json.dumps(before.to_dict()))
    (tmp_path / "after.json").write_text(json.dumps(after.to_dict()))
    from_files = compare(tmp_path / "before.json", str(tmp_path / "after.json"))
    assert from_files.to_dict() == compare(before, after).to_dict()
    assert from_files.to_dict() == compare(_saved(before), _saved(after)).to_dict()


def test_the_delta_renders_what_moved(tmp_path):
    before = _judge(tmp_path, PRICE)
    after = _judge(tmp_path, PRICE + SWALLOWED, Config(disabled={28}))
    text = compare(before, after).render()
    assert "Score" in text and "ErrorHandling" in text
    assert "#18 empty_handler pkg/a.py:" in text
    assert "NOT COMPARABLE" in text
    payload = compare(before, after).to_dict()
    assert set(payload) == {
        "comparable", "reasons", "score", "held_score", "strict_score", "tablets", "new", "fixed", "moved",
        "persisting", "suppressed",
    }
    assert payload["new"][0]["fingerprint"]


# --- what a gate fails -----------------------------------------------------------


def _with_tablet_score(saved: dict, name: str, change: float, flagged: float = 0) -> dict:
    """``saved`` with the Tablet ``name``'s score moved by ``change`` and its
    flagged amount by ``flagged``."""
    moved = json.loads(json.dumps(saved))
    tablet = next(t for t in moved["tablets"] if t["name"] == name)
    tablet["score"] += change
    if flagged:
        tablet["population"]["flagged"] += flagged
    return moved


def test_a_change_regressed_when_a_violation_is_new_or_a_tablet_is_worse(tmp_path):
    # `moses compare` exits 1 on exactly this; a library gate reads the same.
    clean = _saved(_judge(tmp_path, PRICE))
    assert not compare(clean, clean).regressed
    assert compare(clean, _saved(_judge(tmp_path, PRICE + SWALLOWED))).regressed
    assert compare(clean, _with_tablet_score(clean, "Clarity", -0.01, flagged=+1)).regressed
    assert not compare(clean, _with_tablet_score(clean, "Clarity", +0.01, flagged=+1)).regressed


def test_float_noise_does_not_make_a_tablet_worse(tmp_path):
    # Scores are read at two decimals, as a saved Verdict holds them: the same
    # code judged twice must never fail a build on the last bits of a float.
    clean = _saved(_judge(tmp_path, PRICE))
    noisy = compare(clean, _with_tablet_score(clean, "Clarity", -0.004, flagged=+1))
    assert noisy.worse_tablets == [] and not noisy.regressed


CLEAN_CONSTANTS = "\n\n" + "".join(f"X{i} = 'x'\n" for i in range(20))


def test_deleting_clean_code_is_not_a_regression(tmp_path):
    # Deleting clean statements shrinks the population: the same flagged code
    # becomes a larger share and the score falls, though nothing got worse. A
    # gate that failed this would fail every refactor that removes dead code.
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "b.py").write_text(CLEAN_CONSTANTS, encoding="utf-8")
    before = _judge(tmp_path, PRICE + SWALLOWED)
    (tmp_path / "pkg" / "b.py").unlink()
    after = _judge(tmp_path, PRICE + SWALLOWED)
    delta = compare(before, after)
    error_handling = _tablet(delta, "ErrorHandling")
    assert error_handling.score.change < 0
    assert error_handling.flagged.change == 0 and error_handling.population.change < 0
    assert delta.new == [] and delta.worse_tablets == []
    assert not delta.regressed


def test_a_tablet_whose_score_fell_and_flags_more_is_worse(tmp_path):
    # The score alone no longer decides; a fall that comes with more flagged
    # code is still a regression, with or without a new Violation.
    clean = _saved(_judge(tmp_path, PRICE))
    worse = compare(clean, _with_tablet_score(clean, "Clarity", -0.5, flagged=+2))
    assert worse.new == [] and worse.worse_tablets == ["Clarity"] and worse.regressed
    shrunk = compare(clean, _with_tablet_score(clean, "Clarity", -0.5, flagged=-1))
    assert shrunk.worse_tablets == [] and not shrunk.regressed


TANGLED = """\
def tangle(a, b, c, d):
    total = 0
    for i in range(a):
        if i % 7 == 3:
            for j in range(b):
                if j > 42 and c:
                    while d > 17:
                        d -= 3
                        if d == 99:
                            total += 1234
                        elif d == 77:
                            total -= 5678
                        else:
                            total += 31
    return total
"""


def test_an_already_flagged_function_that_grows_is_worse(tmp_path):
    # No new Violation: the tangled function was flagged before and is
    # flagged after. But it grew, so it holds more of the Complexity mass:
    # the Tablet flags more and its score fell. That is a regression.
    before = _judge(tmp_path, PRICE + "\n\n" + TANGLED)
    grown = TANGLED.replace("    total = 0\n", "    total = 0\n" + "    total += a\n" * 6)
    after = _judge(tmp_path, PRICE + "\n\n" + grown)
    delta = compare(before, after)
    complexity = _tablet(delta, "Complexity")
    assert any(v.symbol == "tangle" for v in delta.persisting if v.commandment in (11, 12, 13, 14, 31))
    assert delta.new == []
    assert complexity.flagged.change > 0 and complexity.score.change < 0
    assert "Complexity" in delta.worse_tablets and delta.regressed


def test_a_tablet_without_a_flagged_amount_is_judged_by_its_score(tmp_path):
    # A saved Verdict that does not say what a Tablet flags cannot tell
    # dilution from regression: the score alone decides, as it always did.
    clean = _saved(_judge(tmp_path, PRICE))
    blind = json.loads(json.dumps(clean))
    del next(t for t in blind["tablets"] if t["name"] == "Clarity")["population"]["flagged"]
    lower = _with_tablet_score(blind, "Clarity", -0.01)
    assert compare(clean, lower).worse_tablets == ["Clarity"]
    assert compare(lower, clean).worse_tablets == []


# --- the HeldScore: the Score that only flagged amounts move -----------------


FIXED_LOAD = """\


def load(path):
    return open(path).read()
"""


def _tested(root, *modules: str) -> None:
    """An asserting test that imports ``pkg``'s ``modules``: what it imports
    no Tablet flags as untested, so clean code there is clean everywhere."""
    (root / "tests").mkdir(parents=True, exist_ok=True)
    names = ", ".join(modules)
    (root / "tests" / "test_pkg.py").write_text(
        f"from pkg import {names}\n\n\ndef test_imports():\n    assert {names.replace(', ', ' and ')}\n",
        encoding="utf-8",
    )


def _with_clean_module(root) -> None:
    (root / "pkg").mkdir(parents=True, exist_ok=True)
    (root / "pkg" / "b.py").write_text(CLEAN_CONSTANTS, encoding="utf-8")
    _tested(root, "a", "b")


def _without_clean_module(root) -> None:
    (root / "pkg" / "b.py").unlink()
    _tested(root, "a")


def test_deleting_clean_code_holds_the_held_score(tmp_path):
    # Deleting dead code shrinks the population and the Score falls, though
    # nothing got worse. The HeldScore divides by the population as it was:
    # it stays where it was, so a gate on it never punishes the deletion.
    _with_clean_module(tmp_path)
    before = _judge(tmp_path, PRICE + SWALLOWED)
    _without_clean_module(tmp_path)
    delta = compare(before, _judge(tmp_path, PRICE + SWALLOWED))
    assert delta.new == delta.fixed == []
    assert delta.score.change < 0
    assert delta.held_score.before == delta.score.before
    assert delta.held_score.after == delta.score.before


def test_fixing_a_smell_while_deleting_clean_code_raises_the_held_score(tmp_path):
    # The fix is real, the deletion is not a loss: the HeldScore moves only on
    # the flagged amount the fix took away, whatever the Score did.
    _with_clean_module(tmp_path)
    before = _judge(tmp_path, PRICE + SWALLOWED)
    _without_clean_module(tmp_path)
    delta = compare(before, _judge(tmp_path, PRICE + FIXED_LOAD))
    assert _keys(delta.fixed) == [(18, "empty_handler", "load")]
    assert delta.held_score.after > delta.score.before
    error_handling = _tablet(delta, "ErrorHandling")
    assert error_handling.held_score > error_handling.score.before


def test_adding_clean_code_does_not_raise_the_held_score(tmp_path):
    # Dilution: clean statements added beside the same smells raise the Score
    # while fixing nothing. The HeldScore does not move, so adding code cannot
    # game it.
    _tested(tmp_path, "a")
    before = _judge(tmp_path, PRICE + SWALLOWED)
    _with_clean_module(tmp_path)
    delta = compare(before, _judge(tmp_path, PRICE + SWALLOWED))
    assert delta.new == delta.fixed == []
    assert delta.score.change > 0
    assert delta.held_score.after == delta.score.before


def test_untested_code_added_beyond_the_old_population_is_everything_flagged(tmp_path):
    # Code grown in flagged parts can flag more than the old population held:
    # a held share above 1 scores as everything flagged (0), never below.
    _tested(tmp_path, "a")
    before = _judge(tmp_path, PRICE)
    (tmp_path / "pkg" / "b.py").write_text(CLEAN_CONSTANTS, encoding="utf-8")
    delta = compare(before, _judge(tmp_path, PRICE))
    tests = _tablet(delta, "Tests")
    assert tests.flagged.after > tests.population.before
    assert tests.held_score == 0.0
    assert delta.held_score.after < delta.held_score.before


def test_a_held_score_against_another_benchmark_is_not_given(tmp_path):
    # The HeldScore re-scores the before Verdict's population on the shipped
    # Benchmark's curve: against a Verdict scored on another Benchmark it
    # would compare two different curves, so it is withheld, not guessed.
    before = _saved(_judge(tmp_path, PRICE))
    before["meta"]["benchmark"]["signature"] = "0" * 64
    delta = compare(before, before)
    assert delta.comparable
    assert delta.held_score.before == before["score"]
    assert delta.held_score.after is None
    assert all(t.held_score is None for t in delta.tablets)


def test_incomparable_verdicts_have_no_held_score(tmp_path):
    before = _judge(tmp_path, PRICE)
    delta = compare(before, _judge(tmp_path, PRICE, Config(disabled={25})))
    assert not delta.comparable and delta.held_score.after is None


def test_a_tablet_that_does_not_say_what_it_flags_has_no_held_score(tmp_path):
    # Without the flagged amount there is nothing to hold the population
    # against: the Tablet, and so the mean over the Tablets, is not given.
    clean = _saved(_judge(tmp_path, PRICE))
    blind = json.loads(json.dumps(clean))
    del next(t for t in blind["tablets"] if t["name"] == "Clarity")["population"]["flagged"]
    delta = compare(clean, blind)
    assert _tablet(delta, "Clarity").held_score is None
    assert delta.held_score.after is None
    assert _tablet(delta, "ErrorHandling").held_score is not None


def test_a_tablet_measured_on_one_side_only_gives_no_held_score(tmp_path):
    # The held mean must run over the Tablets the before Score ran over: a
    # Tablet that stopped being measured would drop out of one mean and not
    # the other, and the two would no longer be the same kind of number.
    clean = _saved(_judge(tmp_path, PRICE))
    emptied = json.loads(json.dumps(clean))
    tablet = next(t for t in emptied["tablets"] if t["name"] == "Clarity")
    tablet.update(status="not_measured", score=None, strict_score=None, flagged_share=None, population=None)
    assert compare(clean, emptied).held_score.after is None


def test_the_held_score_is_saved_and_shown(tmp_path):
    before = _judge(tmp_path, PRICE + SWALLOWED)
    delta = compare(before, _judge(tmp_path, PRICE + FIXED_LOAD))
    payload = delta.to_dict()
    assert payload["held_score"] == delta.held_score.to_dict()
    assert [t["held_score"] for t in payload["tablets"]] == [t.held_score for t in delta.tablets]
    first = delta.render().splitlines()[0]
    assert first.startswith(f"Score {before.to_dict()['score']:g} -> ")
    assert f"   held {delta.held_score.before:g} -> {delta.held_score.after:g}" in first
    assert "   strict " in first


# --- deleting dead code makes nothing worse -----------------------------------

# A service-shaped package: `app` serves through `PollRunner.run`, and
# `poll_all_inner` is a dead public wrapper that only forwards to the private
# method doing the work. A campaign could not delete six such wrappers under
# the compare gate; deleting one, with the test that called it, must pass.
POLL_RUNNER = '''\
"""Polls each source once."""


class PollRunner:
    """One poll over the sources it was given."""

    def __init__(self, sources: list[str]) -> None:
        self._sources = sources

    def run(self) -> list[str]:
        """The distinct sources one poll saw, sorted."""
        return sorted(self._poll_all_inner())

    def poll_all_inner(self) -> list[str]:
        return self._poll_all_inner()

    def _poll_all_inner(self) -> list[str]:
        seen: list[str] = []
        for source in self._sources:
            cleaned = self._clean(source)
            if cleaned not in seen:
                seen.append(cleaned)
        return seen

    def _clean(self, source: str) -> str:
        return source.strip().lower()
'''

DEAD_WRAPPER = '''\
    def poll_all_inner(self) -> list[str]:
        return self._poll_all_inner()

'''

POLL_RUNNER_WITHOUT_WRAPPER = POLL_RUNNER.replace(DEAD_WRAPPER, "")

APP = '''\
"""The service: how many distinct sources one poll saw."""

from pkg.poll_runner import PollRunner


def serve(sources: list[str]) -> int:
    """How many distinct sources one poll saw."""
    return len(PollRunner(sources).run())
'''

TEST_APP = '''\
from pkg.app import serve


def test_serve_counts_distinct_sources():
    assert serve(["a", "A ", "b"]) == 2
'''

TEST_WRAPPER = '''\
from pkg.poll_runner import PollRunner


def test_poll_all_inner_dedupes():
    assert PollRunner(["a", "a", "b"]).poll_all_inner() == ["a", "b"]
'''

TEST_RUN = '''\
from pkg.poll_runner import PollRunner


def test_run_dedupes():
    assert PollRunner(["b", "a", "a"]).run() == ["a", "b"]
'''


def _service(root, files: dict[str, str]) -> Verdict:
    """The tree ``root`` holding exactly ``files`` (relative path -> source)
    under ``pkg/`` and ``tests/``, judged."""
    for folder in ("pkg", "tests"):
        for stale in (root / folder).glob("*.py"):
            stale.unlink()
    for name, source in {"pkg/__init__.py": "", **files}.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(source, encoding="utf-8")
    return judge(root)


def _assert_nothing_worse(delta: Delta) -> None:
    # What the compare gate passes: no Violation gained, no Tablet that fell
    # while flagging more, and a HeldScore that did not fall. The Score
    # itself may fall: the population shrank.
    assert delta.comparable
    assert delta.new == [], _keys(delta.new)
    assert delta.worse_tablets == []
    assert not delta.regressed
    assert delta.held_score.after >= delta.held_score.before


@pytest.mark.parametrize(
    "kept_tests",
    [
        pytest.param({"tests/test_run.py": TEST_RUN}, id="another_test_still_imports_the_module"),
        pytest.param({}, id="the_modules_sole_importer_is_tested"),
    ],
)
def test_deleting_a_dead_wrapper_and_its_test_makes_nothing_worse(tmp_path, kept_tests):
    # Deleting dead code makes nothing worse. The wrapper's pass-through is
    # fixed; the test that called it goes with it. Whether another test still
    # imports the module or only the tested `app` does (#26: a module one
    # module alone imports is tested through it), the module stays tested,
    # so a gate that failed this would make dead wrappers undeletable.
    common = {"pkg/app.py": APP, "tests/test_app.py": TEST_APP, **kept_tests}
    before = _service(tmp_path, {"pkg/poll_runner.py": POLL_RUNNER, "tests/test_wrapper.py": TEST_WRAPPER, **common})
    after = _service(tmp_path, {"pkg/poll_runner.py": POLL_RUNNER_WITHOUT_WRAPPER, **common})
    delta = compare(before, after)
    _assert_nothing_worse(delta)
    assert (3, "pass_through", "PollRunner.poll_all_inner") in _keys(delta.fixed)


APP_THROUGH_THE_PRIVATE_PATH = APP.replace(".run()", "._poll_all_inner()")


def test_deleting_the_last_public_method_anything_used_makes_nothing_worse(tmp_path):
    # Deleting dead code makes nothing worse, even when the wrapper was the
    # last public method anything called: the class keeps its private
    # members, used internally and by `app`, and loses only a forwarder.
    runner = POLL_RUNNER.replace(
        '''    def run(self) -> list[str]:
        """The distinct sources one poll saw, sorted."""
        return sorted(self._poll_all_inner())

''',
        "",
    )
    common = {"pkg/app.py": APP_THROUGH_THE_PRIVATE_PATH, "tests/test_app.py": TEST_APP}
    before = _service(tmp_path, {"pkg/poll_runner.py": runner, "tests/test_wrapper.py": TEST_WRAPPER, **common})
    after = _service(tmp_path, {"pkg/poll_runner.py": runner.replace(DEAD_WRAPPER, ""), **common})
    delta = compare(before, after)
    _assert_nothing_worse(delta)
    assert _keys(delta.fixed) == [(3, "pass_through", "PollRunner.poll_all_inner")]


@pytest.mark.xfail(
    strict=True,
    reason="#30 counts a pass-through as a named method: deleting the wrapper "
    "reveals a TinyClass it hid, a new Violation and a worse ModuleDesign",
)
def test_deleting_a_pass_through_that_hid_a_tiny_class_makes_nothing_worse(tmp_path):
    # Deleting dead code makes nothing worse. Here the class keeps one named
    # method besides its storing `__init__`: a TinyClass (#30) after the
    # deletion, and as much of one before it, since the wrapper only forwards
    # to that method. #30 counts the forwarder as a second method, so the
    # smell reads as born by the deletion: `new` holds a tiny_class and
    # ModuleDesign flags the whole class, though the HeldScore rose.
    runner = POLL_RUNNER.replace(
        '''    def run(self) -> list[str]:
        """The distinct sources one poll saw, sorted."""
        return sorted(self._poll_all_inner())

''',
        "",
    ).replace("cleaned = self._clean(source)", "cleaned = source.strip().lower()")
    runner = runner[: runner.index("\n    def _clean")] + "\n"
    common = {"pkg/app.py": APP_THROUGH_THE_PRIVATE_PATH, "tests/test_app.py": TEST_APP}
    before = _service(tmp_path, {"pkg/poll_runner.py": runner, "tests/test_wrapper.py": TEST_WRAPPER, **common})
    after = _service(tmp_path, {"pkg/poll_runner.py": runner.replace(DEAD_WRAPPER, ""), **common})
    delta = compare(before, after)
    assert delta.held_score.after > delta.held_score.before
    _assert_nothing_worse(delta)
