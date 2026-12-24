# Commandment 33: Dead code

## Summary
Code that cannot run or that nothing uses. It still has to be read, kept compiling and carried through every refactoring. #33 flags statements after an exit, private definitions nothing refers to and parameters a function never reads. For an **Application** (`[tool.moses.rules.C33] application = true`) it also flags public names and package modules no source uses. Its **Violations** feed the Hygiene **Tablet**, charged by the statements their **Spans** touch. No **Budget**.

Fowler's *Refactoring* lists dead code as a smell to delete, not keep "in case": version control remembers it. Martin's *Clean Code* makes the same call. Code a test calls but nothing else does is still dead to the people who use the program.

## Target Shape
Every statement can run; every definition has a caller in the source; every parameter is read. In an Application, every public function, class and module is reached from the source or named in the project files, not only from the tests.

## Violation Shape
- `unreachable`: statements after a `return`, `raise`, `continue` or `break` in the same block. The Span is those statements. A lone `yield`, `pass` or `...` there is a placeholder and is left alone.
- `unused_private`: a module-level function or class with a private name that nothing in the Codebase refers to. The Span is the whole definition.
- `unused_parameter`: a parameter the body of a module-level function never reads, when the Codebase calls that function and never hands it on as a value. The Span is the parameter.
- `unused_public` (Application only): a module-level public function or class, or a public method of a class with no base but `object`, that no non-test file refers to outside its own definition. The Span is the definition and the symbol its name (`Class.method`). The detail `tests` counts how often test files refer to it, so "kept alive by tests" is visible.
- `orphan_module` (Application only): a non-test module inside a regular package (its directory has `__init__.py`) that no other non-test module imports at run time and whose dotted name no string of another non-test file holds. The Span is the module, line 1 to its last statement. Its definitions are not reported on their own.

A reference is a name read, an attribute, a `from x import name`, or a word in a string of up to 200 characters (`__all__`, `getattr(module, "name")`, a quoted annotation, `importlib.import_module("pkg.plugins.slack")`). In an Application, words in the files at the root that start the code count too: `pyproject.toml`, `setup.cfg`, `setup.py` (unless it is judged as source), `tox.ini`, `Makefile`, `Procfile`, `Dockerfile` and `Dockerfile.*`, `docker-compose*.yml`/`.yaml` and `compose*.yml`/`.yaml`. So an entry point (`serve = "pkg.cli:main"`) is a use of `main` and of `pkg.cli`, and `CMD uvicorn app.main:app` a use of `app.main` and `app`.

## What is left alone
- Decorated definitions (a class's `@dataclass` aside): a decorator may hand them to a framework that calls them by contract.
- Dunders, and in `unused_parameter` methods, nested functions, stubs, `*args`/`**kwargs`, `_`-prefixed parameters, callbacks and functions the Codebase never calls by name.
- Methods of a subclass: its base or a framework may call them. Methods of a class already reported as unused.
- `__init__.py`, `__main__.py`, `conftest.py`, a module with an `if __name__ == "__main__":` block, and modules outside any package. A module in `a/b/` where `b/` has `__init__.py` and `a/` has none is in a package (`b`), and can be an orphan.
- Modules a framework imports by file name, never by an import statement: Django's `admin.py`, `apps.py`, `models.py`, `urls.py`, `views.py`, `signals.py`, `tests.py`, Celery's `tasks.py`, and anything in a `migrations` package. Their definitions are still judged by `unused_public`.

## Why Application mode is opt-in
In a library, a public name with no caller inside the Codebase is normal: it is the API, and its callers are elsewhere. In an Application nothing outside calls in, so a public name no source uses is as dead as a private one. Tests do not count as uses there: a feature scaffolded with tests and never wired in is exactly what the mode is for. The default is off, and the default output is unchanged.

## Anti Patterns
- A module with its own test file that the application never imports.
- A public function only a test calls.
- Code after a `return`, kept "for later".

## How to Fix
Delete it. If a feature was meant to be wired in, wire it in (import the module where it is used, call the function from the route or command), and the Violation goes. `__all__` is for a real public API, not for keeping a name alive: listing a dead name there is the decoy pinned as an accepted residual. For an entry point Moses cannot see (a CI command, a systemd unit), put `# moses: ignore[C33]` with the reason on the line above the definition: the Violation leaves the Score and still counts in the strict Score.

## Known limits
- A name written in any short string counts as a use, so listing a dead name in `__all__` or in a decoy string clears it: an accepted residual, pinned in `tests/unit/test_adversarial_gaming.py`.
- A private name reached only through a computed `getattr`, or a method reached only through `getattr(self, "visit_" + kind)`, reads as unused.
- An entry point named only outside those root files (a CI command, a systemd unit, a script in a subdirectory) is not seen; nor is a module a framework loads by a file name not in the list. Suppress the Violation with a reason.
- A module named `models.py` (or another name in the list) that no framework loads is never an orphan.
- A method name is matched by name alone: any `x.total` anywhere keeps every `total` method alive.

## Interactions
An unused import is #7's; commented-out code is #17's. A module only tests import also reads as tested to #26, which is why tests must not count as uses here.
