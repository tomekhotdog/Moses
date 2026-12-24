# Commandment 30: Pattern parsimony

## Summary
Over-engineering: abstraction machinery a Codebase does not need. #30 flags a **TinyClass**, a function in disguise, and a **LoneAbstraction**, an abstraction with at most one implementer. Both are charged to ModuleDesign; the **Span** of both is the whole class.

## Target Shape
Behaviour that needs no state after construction is a function. An abstraction exists because more than one implementation, or a caller asking for the contract, needs it.

## Violation Shape
- `tiny_class` (detail `methods`): an `__init__` that only stores its arguments on `self`, no other dunder, and one named method (up to `tiny_method_max`, 1) that assigns nothing on `self`. `Greeter(name).greet(other)` is `greet(name, other)`. The class stands alone (no base but `object`/`Generic`), nothing in the Codebase inherits from it, and no parameter is annotated with it.
- `lone_abstraction` (detail `subclasses`): an ABC or `@abstractmethod` class with at most one direct subclass in the Codebase, that no parameter asks for.

## What counts as a named method
Every method that is not a dunder, except a forwarder: a method whose body (docstring aside) is one `return` or expression that calls another method of the same class on `self`, handing on exactly its own parameters as plain positional names, with no keywords, optionally under `await`. This is the shape #3 flags as `pass_through` (`def welcome(self, other): return self.greet(other)`), and both rules read it from one predicate. Decorators do not change it. A forwarder adds no behaviour. Counted, it would hide a TinyClass behind #3's two-statement Violation, and deleting it as dead code would make the TinyClass look new.

A method still counts when it also does work of its own: it uses the call's result (`self.greet(other).upper()`), computes an argument, passes a keyword, has another statement, or calls a stored object or callable (`self.name.upper()`, `self.callback(other)`) rather than a method of the class.

## What is left alone
- A class with a base: one method says nothing about the size of a subclass (a framework hook, a Strategy, one variant among many).
- A class with no named method, or with a dunder besides `__init__`: a value, a sentinel, a descriptor, a callable, a proxy.
- A class others inherit from, or one that leaves a method to subclasses (`raise NotImplementedError`).
- A class whose constructor builds or checks something, whose method keeps state, or that a signature asks for.
- Nested classes (`Meta`, `Config`) and data types (**TinyTypes**, which #27 rewards).

## Interactions
Deleting a dead forwarder fixes #3's `pass_through` and leaves #30 unchanged. Turning a TinyClass into a function also removes the indirection #1 and #4 measure.
