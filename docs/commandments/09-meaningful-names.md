# Commandment 9: Meaningful names

## Summary
Two deterministic signals over non-test files: single-character locals that stay live across a wide stretch of a function, and public defs/classes with names too short to carry meaning. Metric: violations per kLOC (non-blank, non-test). Curve: `100 − slope × violations_per_kloc`.

Martin (*Clean Code* ch.2) makes intention-revealing names the first duty of the professional: a name should answer why it exists and what it does, and the length of a name should grow with the size of its scope. A tight loop index `i` is idiomatic; an `x` that threads through forty lines forces the reader to carry its meaning in working memory, and a two-character public API name gives callers nothing at all.

## Target Shape
Descriptive locals wherever the live range is wide; public functions and classes named with real words; single letters confined to tight scopes (comprehension targets are exempt — they have their own scope in Python 3).

## Violation Shape
- `cryptic_name` — a single-character local (except `_`) whose live range (first store to last use) exceeds `live_range_budget` lines.
- `short_public_name` — a module-level public def/class whose name is shorter than `min_public_name_len` characters.

## Anti Patterns
- `x = data` at the top of a function that is still using `x` twenty lines later.
- `def go(...)` or `class DB:` as public API.

## How to Fix
Rename wide-range single letters after what they hold (`row`, `total`, `node`); rename short public defs/classes after what they do or represent — or, often better, shrink the live range (#23) until the short name is honest again.

## Interactions
Narrow live ranges (#23) shrink the window where a cryptic name can hurt; renaming often accompanies splitting functions (#11); shared vocabulary is policed by one name per concept (#10).

---
*Weight 3 · Martin, Clean Code ch.2 · implemented*
