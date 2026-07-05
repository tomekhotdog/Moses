"""C9 meaningful names + C10 one name per concept: deterministic naming heuristics."""

from __future__ import annotations

from pathlib import Path

from moses.commandments.c09_meaningful_names import MeaningfulNames
from moses.commandments.c09_meaningful_names import RuleConfig as C09Config
from moses.commandments.c10_one_name_per_concept import OneNamePerConcept
from moses.commandments.c10_one_name_per_concept import RuleConfig as C10Config
from moses.models import Codebase, SourceFile


def _cb(files: dict[str, str]) -> Codebase:
    return Codebase(
        root=Path("."),
        files=[SourceFile(path=Path(rel), relpath=rel, text=text) for rel, text in files.items()],
    )


CRYPTIC = '''
def process(data):
    x = data
    a = []
    for item in x:
        a.append(item * 2)
    b = sum(a)
    c = b / len(a)
    d = c * 100
    total = d + 1
    scaled = total * 2
    shifted = scaled - 3
    capped = shifted + 4
    final = capped * 5
    return final + len(x) + len(a)
'''  # x (3->15) and a (4->15) live ranges span > 10 lines

SHORT_LOOP = "def f(items):\n    return [i * 2 for i in items]\n"

# Two separate one-line comprehensions reusing the target name `a`, far apart.
# Comprehension targets have their own scope in Python 3 — they must NOT be
# merged into one wide function-level live range.
COMPREHENSIONS = '''
def transform(rows):
    doubled = [a * 2 for a in rows]
    total = 0
    total += sum(doubled)
    total += len(rows)
    total += max(doubled)
    total += min(doubled)
    total -= 1
    total *= 2
    total += 7
    total -= 3
    total += 11
    tripled = [a * 3 for a in rows]
    return doubled + tripled + [total]
'''


def test_wide_scope_single_char_flagged():
    r = MeaningfulNames().evaluate(_cb({"src/m.py": CRYPTIC}), C09Config())
    assert r.status == "measured"
    cryptic = [v for v in r.violations if v["reason"] == "cryptic_name"]
    assert cryptic, "expected at least one cryptic_name violation"
    assert {v["name"] for v in cryptic} & {"x", "a"}


def test_short_loop_vars_clean():
    r = MeaningfulNames().evaluate(_cb({"src/m.py": SHORT_LOOP}), C09Config())
    assert r.status == "measured"
    assert [v for v in r.violations if v["reason"] == "cryptic_name"] == []


def test_comprehension_targets_not_merged():
    r = MeaningfulNames().evaluate(_cb({"src/m.py": COMPREHENSIONS}), C09Config())
    assert r.status == "measured"
    assert [v for v in r.violations if v["reason"] == "cryptic_name"] == []


def test_short_public_def_flagged():
    r = MeaningfulNames().evaluate(_cb({"src/m.py": "def go(x):\n    return x\n"}), C09Config())
    assert r.status == "measured"
    short = [v for v in r.violations if v["reason"] == "short_public_name"]
    assert [v["function"] for v in short] == ["go"]


def test_private_short_def_clean():
    r = MeaningfulNames().evaluate(_cb({"src/m.py": "def _go(x):\n    return x\n"}), C09Config())
    assert [v for v in r.violations if v["reason"] == "short_public_name"] == []


def test_c09_empty_not_measured():
    r = MeaningfulNames().evaluate(_cb({"src/m.py": "VALUE = 1\n"}), C09Config())
    assert r.status == "not_measured"


MIXED = "def get_user(u):\n    return u\n\ndef fetch_account(a):\n    return a\n"
CONSISTENT = "def get_user(u):\n    return u\n\ndef get_account(a):\n    return a\n"


def test_mixed_synonyms_flagged():
    r = OneNamePerConcept().evaluate(_cb({"src/m.py": MIXED}), C10Config())
    assert r.status == "measured"
    assert len(r.violations) == 1
    v = r.violations[0]
    assert v["reason"] == "mixed_synonyms"
    assert v["cluster"] == ["fetch", "get"]


def test_consistent_prefixes_clean():
    r = OneNamePerConcept().evaluate(_cb({"src/m.py": CONSISTENT}), C10Config())
    assert r.status == "measured"
    assert r.violations == []
    assert r.score_contribution == 100.0


def test_c10_no_clusters_not_measured():
    r = OneNamePerConcept().evaluate(_cb({"src/m.py": "def zorble():\n    pass\n"}), C10Config())
    assert r.status == "not_measured"
