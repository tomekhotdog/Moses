# Commandment 8: Dependency architecture

## Summary
Moses' first cross-file rule: the in-codebase import graph must stay a clean DAG with modest coupling. Three detectors over the graph — import cycles (Tarjan SCCs with more than one member), modules whose fan-out exceeds budget, and god modules hot in both directions. Metric: implicated modules / all modules. Curve: `100 − slope × ratio`.

A tangled dependency graph is the structural signature of tactical programming. Martin's Acyclic Dependencies Principle demands a cycle-free dependency graph — once modules import each other, no member can be released, tested, or understood alone — and Ousterhout (ch.3) shows how each tactical shortcut that "just imports one more thing" compounds into a system where every change requires cross-module reasoning. The import graph is where strategic investment (or its absence) becomes measurable.

## Target Shape
Acyclic imports; each module depends on a handful of others; no single hub that everything routes through. High fan-in alone is fine — a widely-imported `models`/`base` kernel is a *stable abstraction* (Martin, SAP), the healthy shape.

## Violation Shape
- `cycle` — modules in an import cycle (a Tarjan SCC with >1 member); cycles force cross-module reasoning, no member can be understood alone.
- `fan_out` — a module importing more than `fanout_budget` in-codebase modules; it knows too much of the system (for package `__init__` modules only cross-package edges count — aggregating your own subtree is packaging).
- `god_module` — fan_in + fan_out above `god_threshold` AND fan-out at least `god_min_fanout`; a true hub couples both directions.

## Anti Patterns
- A `utils` or `core` module that half the codebase imports and that itself imports half the codebase.
- Two modules importing each other to share a constant.

## How to Fix
Break cycles by extracting the shared piece into a module both sides import (or inverting one edge behind an interface); shrink fan-out by splitting the module along its responsibilities; dismantle god modules by moving behaviour toward its data until the hub is either a pure stable abstraction (high fan-in, low fan-out) or gone.

## Interactions
Cycles usually signal shallow module boundaries (#1) and tight coupling (#2); breaking them often means pulling complexity down (#5).

---
*Weight 3 · Martin, ADP; Ousterhout ch.3 · implemented*
