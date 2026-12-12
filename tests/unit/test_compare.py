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


def test_renaming_a_function_moves_its_violations(tmp_path):
    # EXPECTED: a Fingerprint names its enclosing symbol, so a renamed
    # function's Violations are fixed under the old name and new under the
    # new one. The counts balance; nothing else moves.
    before = _judge(tmp_path, PRICE + SWALLOWED)
    after = _judge(tmp_path, PRICE.replace("price", "cost") + SWALLOWED)
    delta = compare(before, after)
    moved = _keys(v for v in before.violations if v.symbol == "price")
    assert moved
    assert _keys(delta.fixed) == moved
    assert _keys(delta.new) == [(n, reason, "cost") for n, reason, _symbol in moved]
    assert all(v.symbol != "price" for v in delta.persisting)


def test_two_identical_violations_stay_distinct_and_an_unrelated_edit_does_not_swap_them(tmp_path):
    before = _judge(tmp_path, PRICE + SWALLOWED)
    magic = sorted((v for v in before.violations if v.commandment == 25), key=lambda v: v.line)
    assert len(magic) == 2 and magic[0].fingerprint != magic[1].fingerprint
    after = _judge(tmp_path, GREETING + PRICE + SWALLOWED.replace("open(path)", "open(path, 'rb')"))
    shifted = {v.fingerprint: v.line for v in after.violations if v.commandment == 25}
    shift = GREETING.count("\n")
    assert shifted == {v.fingerprint: v.line + shift for v in magic}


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
        "comparable", "reasons", "score", "strict_score", "tablets", "new", "fixed", "persisting", "suppressed"
    }
    assert payload["new"][0]["fingerprint"]


# --- what a gate fails -----------------------------------------------------------


def _with_tablet_score(saved: dict, name: str, change: float) -> dict:
    moved = json.loads(json.dumps(saved))
    next(t for t in moved["tablets"] if t["name"] == name)["score"] += change
    return moved


def test_a_change_regressed_when_a_violation_is_new_or_a_tablet_is_worse(tmp_path):
    # `moses compare` exits 1 on exactly this; a library gate reads the same.
    clean = _saved(_judge(tmp_path, PRICE))
    assert not compare(clean, clean).regressed
    assert compare(clean, _saved(_judge(tmp_path, PRICE + SWALLOWED))).regressed
    assert compare(clean, _with_tablet_score(clean, "Clarity", -0.01)).regressed
    assert not compare(clean, _with_tablet_score(clean, "Clarity", +0.01)).regressed


def test_float_noise_does_not_make_a_tablet_worse(tmp_path):
    # Scores are read at two decimals, as a saved Verdict holds them: the same
    # code judged twice must never fail a build on the last bits of a float.
    clean = _saved(_judge(tmp_path, PRICE))
    noisy = compare(clean, _with_tablet_score(clean, "Clarity", -0.004))
    assert noisy.worse_tablets == [] and not noisy.regressed
