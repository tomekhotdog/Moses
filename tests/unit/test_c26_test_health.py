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
