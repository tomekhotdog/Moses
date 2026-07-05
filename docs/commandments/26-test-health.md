# Commandment 26: Test health

## Summary
Is the codebase actually tested? The score blends the test/source non-blank-LOC ratio (saturating at `full_credit_ratio`) with assertion density across test functions. Metric: the ratio. A test-free codebase is **measured with score 0**, never `not_measured` — zero tests must never grade well (spec invariant 6).

The testing canon is unanimous that untested code is unverified code: Beck's *Test-Driven Development* makes the test the executable specification of behaviour, and a suite earns that role only if it exists in proportion to the source and actually asserts outcomes. A test that executes code but asserts nothing can never fail, so it specifies nothing — assertion density is the cheapest deterministic proxy for whether tests carry meaning.

## Target Shape
A test tree comparable in size to the source (ratio credit saturates at `full_credit_ratio`, default 1:2 test-to-source LOC); one behaviour per test; every test function makes at least one real assertion (`assert`, `self.assert*`, or `pytest.raises`).

## Violation Shape
- `no_assertions` — a test function that executes code without asserting anything; it can only fail by crashing.

A low test/source ratio drags the score without per-function violations — it is a whole-tree signal, reported in the `s_ratio` detail.

## Anti Patterns
- Assert-free smoke tests that only check nothing raised.
- A `tests/` directory with three files beside a 10-kLOC source tree.

## How to Fix
Write pytest tests beside every uncovered public behaviour, growing the test tree toward the saturation ratio; give every assert-free test a real assertion about an outcome (return value, state change, or raised exception) — or delete it if there is nothing to assert.

## Interactions
Strong assertions here raise the mutation kill rate (#20), the opt-in deep check that assertions actually catch bugs; import-time side effects (#7) make code harder to test at all.

---
*Weight 3 · testing canon; Beck · implemented*
