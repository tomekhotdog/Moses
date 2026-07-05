# Commandment 10: One name per concept

## Summary
One verb per concept: collect the first `_`-segment of every public function/method name in non-test files; for each curated synonym cluster (get/fetch/retrieve, create/make/build, delete/remove/destroy, find/search/lookup, update/modify/change), the cluster is *present* when any of its verbs is used and *mixed* when two or more are. Metric: mixed clusters / present clusters. Curve: `100 − slope × ratio`.

Martin (*Clean Code* ch.2) calls this "pick one word per concept": a codebase that spells the same operation `get_` here and `fetch_` there forces every reader to wonder whether the difference means something. A consistent vocabulary is compression for cognitive load — once you know the codebase says `fetch_`, every `fetch_*` name is free to read.

## Target Shape
Each concept uses exactly one verb prefix across the public API: all `get_`, or all `fetch_` — never both.

## Violation Shape
- `mixed_synonyms` — two or more verbs from the same synonym cluster used as public-function prefixes in the same codebase.

## Anti Patterns
- `get_user()` in one module and `fetch_account()` in another.
- Renaming half the call sites during a refactor and leaving the rest.

## How to Fix
Pick the cluster's dominant verb and rename the outliers to it (a mechanical, behaviour-preserving rename); if two verbs really do mean different things in your domain, make the difference explicit in the rest of the name instead of relying on the synonym.

## Interactions
Consistent verbs make duplication (#16) and pass-throughs (#3) easier to spot; shared vocabulary is the naming half of meaningful names (#9).

---
*Weight 2 · Martin, Clean Code ch.2 · implemented*
