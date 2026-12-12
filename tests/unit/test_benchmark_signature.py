"""The Benchmark's quantiles hold only for the detectors that produced them.
The shipped table signs those detectors; a detector or a default changed
since then must fail here, by name, until the Benchmark is rebuilt."""

from __future__ import annotations

import copy
import json

from evals.benchmark.build import SHIPPED_TABLE, code_digest, detector_signature, stale_parts


def test_the_shipped_benchmark_was_judged_by_the_detectors_in_this_tree():
    # A detector or a default changed without a rebuild ships scores against
    # quantiles no detector here produced.
    shipped = json.loads(SHIPPED_TABLE.read_text(encoding="utf-8"))
    stale = stale_parts(shipped.get("signature"), detector_signature())
    assert not stale, "the Benchmark is stale, rebuild it (python -m evals.benchmark.build): " + "; ".join(stale)


def test_a_changed_detector_is_named_by_its_rule():
    recorded = detector_signature()
    current = copy.deepcopy(recorded)
    current["sources"]["commandments/c11_small_functions.py"] = "0" * 64
    current["sources"]["tablets.py"] = "0" * 64
    assert stale_parts(recorded, current) == [
        "#11 source changed (commandments/c11_small_functions.py)",
        "tablets.py source changed",
    ]


def test_a_changed_default_is_named_with_both_values():
    # A Budget moved without a rebuild is the change this guards against most:
    # every FlaggedShare of the Benchmark was measured at the old value.
    recorded = detector_signature()
    current = copy.deepcopy(recorded)
    old = recorded["defaults"]["11"]["statement_budget"]
    current["defaults"]["11"]["statement_budget"] = old + 5
    assert stale_parts(recorded, current) == [f"#11 default statement_budget: {old} -> {old + 5}"]


def test_a_new_or_removed_detector_is_named():
    recorded = detector_signature()
    current = copy.deepcopy(recorded)
    current["sources"]["commandments/c35_new.py"] = current["sources"].pop(
        "commandments/c34_comments.py"
    )
    assert stale_parts(recorded, current) == [
        "#34 source removed (commandments/c34_comments.py)",
        "#35 source added (commandments/c35_new.py)",
    ]


def test_a_table_without_a_signature_is_stale():
    assert stale_parts(None, detector_signature()) == ["the table records no signature"]


def test_comments_and_layout_are_not_a_change_but_code_is():
    # Rebuilding takes the better part of an hour; re-wrapping a detector or
    # rewording its comments changes nothing it measures.
    assert code_digest("x = f(a,\n      b)  # why\n") == code_digest("x = f(a, b)\n")
    assert code_digest("x = f(a, b)\n") != code_digest("x = f(b, a)\n")


def test_the_signature_covers_every_detector_and_every_default():
    signature = detector_signature()
    assert "tablets.py" in signature["sources"]
    assert "commandments/_complexity.py" in signature["sources"]  # shared helpers measure too
    assert signature["defaults"]["25"]["allowed"] == [-1, 0, 1]  # a set, written in order
    assert {"32", "33", "34"} <= set(signature["defaults"])  # preview rules are judged too


def test_a_detector_that_runs_only_with_deep_is_not_signed():
    # The Benchmark is judged without --deep, so #20 never measured a share
    # in it: its code is not what the quantiles depend on, and changing it
    # must not make the table stale (rebuilding takes an hour).
    signature = detector_signature()
    assert "commandments/c20_mutation.py" not in signature["sources"]
    assert "20" not in signature["defaults"]
    assert "commandments/c11_small_functions.py" in signature["sources"]


def test_the_code_index_every_detector_reads_is_signed():
    # The CodeIndex decides which nodes, functions and classes every detector
    # sees: a change there can move any share without touching a detector.
    assert "code_index.py" in detector_signature()["sources"]


def test_what_decides_which_files_are_judged_is_signed():
    # Discovery, default excludes and the declared tests decide each
    # repository's population: a change there moves shares as surely as a
    # detector's.
    assert {"loader.py", "models.py", "config.py"} <= set(detector_signature()["sources"])
