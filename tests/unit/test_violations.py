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
