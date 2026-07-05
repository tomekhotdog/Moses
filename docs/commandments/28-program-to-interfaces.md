# Commandment 28: Program to interfaces

## Summary
Of the parameters annotated with an in-codebase class, what fraction name a concrete behaviour class (≥ `min_behavior_methods` non-dunder methods, neither a contract nor a data type) instead of a contract (ABC/Protocol) or a data concept (dataclass/Enum/NamedTuple/Exception — TinyTypes stay rewarded)? Only non-test functions are scanned; `self`/`cls` are skipped. Curve: `100 − slope × ratio`. `not_measured` when the codebase defines no contracts at all (C30 owns their absence) or no parameter is annotated with an in-codebase class.

"Program to an interface, not an implementation" is the first principle of the Gang of Four, and Martin's Dependency Inversion Principle gives it teeth: high-level code should depend on abstractions, because a dependency on a concrete class hard-wires you to one implementation, blocks substitution and test doubles, and turns every change to that class into a change to its callers.

## Target Shape
Function and method parameters typed with your ABCs/Protocols (or data concepts like dataclasses); concrete classes appear only at construction sites, never as dependency annotations.

## Violation Shape
- `concrete_dependency` — a parameter annotated with a concrete class that has real behaviour (several non-dunder methods) even though the codebase defines contracts it could depend on instead.

## Anti Patterns
- `def handler(store: SqlStore)` when `Store` (the ABC it implements) would do.
- Defining an ABC/Protocol and then bypassing it by typing against the implementation.

## How to Fix
Retype the parameter with the contract the concrete class implements; if no contract exists yet and multiple implementations are plausible, extract a Protocol from the methods the caller actually uses — and if only one implementation will ever exist, consider whether the class should be a data concept instead.

## Interactions
Only fires when contracts exist — C30 (pattern parsimony) owns their absence and their loneliness; data concepts stay rewarded by #27; composition over inheritance (#29) supplies the collaborators worth abstracting.

---
*Weight 3 · GoF; DIP · implemented*
