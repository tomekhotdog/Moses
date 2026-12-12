"""#1 flags the shallow module: one whose interface is nearly as large as
what it hides, so that using it costs about as much as doing the work."""

from __future__ import annotations

import pytest

from moses.commandments.c01_deep_modules import DeepModules, RuleConfig

SHALLOW = """
    def get_name(user):
        return user.name

    def get_email(user):
        return user.email

    def get_age(user, today):
        return today - user.born
"""

DEEP = """
    def report(orders):
        totals = {}
        for order in orders:
            key = order.customer
            if key not in totals:
                totals[key] = 0
            totals[key] += order.amount
        lines = []
        for key in sorted(totals):
            lines.append(f"{key}: {totals[key]}")
        return lines
"""


def _detect(make_codebase, files, config=RuleConfig()):
    return DeepModules().detect(make_codebase(files), config)


def test_a_shallow_module_is_flagged_at_its_public_signatures(make_codebase):
    # The evidence of a shallow module is its interface: the signatures a
    # caller must learn. Its body is what the interface fails to hide.
    found = _detect(make_codebase, {"shallow.py": SHALLOW, "deep.py": DEEP})
    assert [(v.reason, v.file, v.line, v.end_line, v.symbol) for v in found] == [
        ("shallow_module", "shallow.py", 1, 1, "get_name"),
        ("shallow_module", "shallow.py", 4, 4, "get_email"),
        ("shallow_module", "shallow.py", 7, 7, "get_age"),
    ]
    # 6 statements behind 3 functions and 4 parameters
    assert found[0].detail == {"depth": 0.86, "statements": 6, "surface": 7}


def test_a_large_shallow_module_weighs_its_interface_not_its_size(make_codebase):
    # A 2,000-line facade of wide signatures (httpx's client) must not weigh
    # 2,000 lines: the share is its signatures over its statements.
    from moses.tablets import statement_share

    codebase = make_codebase({"shallow.py": SHALLOW})
    found = DeepModules().detect(codebase, RuleConfig())
    assert statement_share(found, codebase.files) == pytest.approx(3 / 6)


def test_a_one_line_function_is_flagged_at_its_def_not_its_body(make_codebase):
    source = "def get_name(user): return user.name\ndef get_email(user): return user.email\n"
    codebase = make_codebase({"a.py": source})
    found = DeepModules().detect(codebase, RuleConfig())
    assert [(v.line, v.column) for v in found] == [(1, 0), (2, 0)]
    from moses.tablets import statement_share

    assert statement_share(found, codebase.files) == pytest.approx(2 / 4)


def test_depth_counts_statements_so_layout_cannot_buy_it(make_codebase):
    # The retired v2 rule divided lines by surface: wrapping every call deepened it.
    wrapped = SHALLOW.replace("user.name", "(\n            user\n            .name\n        )")
    padded = wrapped.replace("def get_email", "# a comment\n    # another\n\n\n    def get_email")
    assert {v.detail["depth"] for v in _detect(make_codebase, {"a.py": padded, "b.py": DEEP})} == {0.86}


def test_private_helpers_and_closures_are_depth_not_surface(make_codebase):
    source = """
        def public(a):
            def inner(x, y, z):
                return x + y + z
            return _helper(a, 1, 2) + inner(a, a, a)

        def _helper(a, b, c):
            return a + b + c

        class _Hidden:
            def method(self, a, b, c, d):
                return a
    """
    found = _detect(make_codebase, {"a.py": source}, RuleConfig(depth_budget=100.0))
    assert found[0].detail == {"depth": 4.5, "statements": 9, "surface": 2}


def test_public_methods_of_public_classes_are_surface(make_codebase):
    source = """
        class Account:
            def __init__(self, owner, balance):
                self.owner = owner
                self.balance = balance

            def deposit(self, amount):
                self.balance += amount

            def _audit(self, entry):
                return entry

            class Statement:
                def lines(self):
                    return []
    """
    found = _detect(make_codebase, {"a.py": source}, RuleConfig(depth_budget=100.0))
    # __init__(2) + deposit(1) + Statement.lines(0), one each for the names
    assert found[0].detail["surface"] == 3 + 2 + 1


def test_the_budget_is_exclusive_and_configurable(make_codebase):
    files = {"a.py": "def f(a):\n    x = a\n    y = x\n    return y\n"}  # 4 statements / 2
    assert _detect(make_codebase, files, RuleConfig(depth_budget=2.0)) == []
    assert [v.detail["depth"] for v in _detect(make_codebase, files, RuleConfig(depth_budget=2.01))] == [2.0]


def test_a_module_without_a_public_function_is_not_judged(make_codebase):
    constants = {"settings.py": "DEBUG = True\nNAME = 'x'\n", "_impl.py": "def _f(a, b, c):\n    return a\n"}
    assert _detect(make_codebase, constants) is None
    assert _detect(make_codebase, {**constants, "deep.py": DEEP}) == []
    assert _detect(make_codebase, {**constants, "shallow.py": SHALLOW}) != []


def test_a_file_that_does_not_parse_is_skipped(make_codebase):
    assert _detect(make_codebase, {"a.py": "def broken(:\n"}) is None


def _overloaded(decorator: str) -> str:
    signatures = "".join(
        f"@{decorator}\ndef parse(value: {kind}, strict: bool, base: int, sep: str) -> {kind}: ...\n\n"
        for kind in ("int", "str", "bytes", "float", "list", "dict")
    )
    body = "".join(f"    step{i} = work(value, {i})\n" for i in range(23))
    return f"{signatures}def parse(value, strict, base, sep):\n{body}    return step0\n"


@pytest.mark.parametrize("decorator", ["overload", "typing.overload"])
def test_overload_signatures_are_no_surface_of_their_own(make_codebase, decorator):
    # One real function of 25 statements behind six typing signatures: the
    # caller learns one function, not seven.
    found = _detect(make_codebase, {"a.py": _overloaded(decorator)})
    assert found == []
    assert _detect(make_codebase, {"a.py": _overloaded("register")})[0].detail["surface"] == 7 * 5  # guard


def test_abstract_methods_and_property_setters_are_no_surface_of_their_own(make_codebase):
    # An abstract method is the contract a subclass fills in; a setter or a
    # deleter is the property the getter already put on the surface.
    source = """
        import abc

        class Shape(abc.ABC):
            @abc.abstractmethod
            def area(self, unit, precision):
                ...

            @abstractmethod
            def scale(self, factor, origin):
                ...

            @property
            def name(self):
                return self._name

            @name.setter
            def name(self, value):
                self._name = value

            @name.deleter
            def name(self):
                del self._name
    """
    found = _detect(make_codebase, {"a.py": source}, RuleConfig(depth_budget=100.0))
    assert found[0].detail["surface"] == 1  # the getter
    plain = source.replace("@abc.abstractmethod", "@cached").replace("@abstractmethod", "@cached")
    plain = plain.replace("@name.setter", "@cached").replace("@name.deleter", "@cached")
    assert _detect(make_codebase, {"a.py": plain}, RuleConfig(depth_budget=100.0))[0].detail["surface"] == 3 + 3 + 1 + 2 + 1


ROUTER = """
    from fastapi import APIRouter, Depends

    router = APIRouter(prefix="/items")


    def token(x_token):
        if not x_token:
            raise ValueError(x_token)


    @router.get("/")
    async def read_items(session, skip, limit):
        return session.items(skip=skip, limit=limit)


    @router.get("/{item_id}")
    async def read_item(item_id, session):
        return session.item(item_id)


    @router.post("/")
    async def create_item(item, session):
        return session.add_item(item)
"""


def test_handlers_registered_on_an_object_of_the_module_are_no_surface(make_codebase):
    # A route handler or a click subcommand is called by the router or the
    # group it is registered on, never by a caller of the module: the
    # Idioms check flagged every FastAPI router and click group.
    found = _detect(make_codebase, {"routes.py": ROUTER}, RuleConfig(depth_budget=100.0))
    assert [(v.symbol, v.detail["surface"]) for v in found] == [("token", 2)]
    plain = ROUTER.replace('@router.get("/")', "").replace('@router.get("/{item_id}")', "")
    plain = plain.replace('@router.post("/")', "")
    assert _detect(make_codebase, {"routes.py": plain}, RuleConfig(depth_budget=100.0))[0].detail[
        "surface"
    ] == 2 + 4 + 3 + 3


def test_a_click_group_of_the_module_registers_its_commands(make_codebase):
    source = """
        import click

        @click.group()
        def cli():
            pass

        @cli.command()
        @click.argument("src")
        def clone(src, dest, shallow):
            print(src, dest, shallow)

        @cli.command()
        def commit(message):
            print(message)
    """
    found = _detect(make_codebase, {"cli.py": source}, RuleConfig(depth_budget=100.0))
    assert [(v.symbol, v.detail["surface"]) for v in found] == [("cli", 1)]
    # A decorator from elsewhere (`click.command`, `functools.lru_cache`)
    # leaves the function on the surface: its caller may be anyone.
    imported = source.replace("@cli.command()", "@click.command()")
    assert _detect(make_codebase, {"cli.py": imported}, RuleConfig(depth_budget=100.0))[0].detail[
        "surface"
    ] == 1 + 4 + 2


CONTRACT = """
    class Store:
        def get(self, key, default):
            raise NotImplementedError

        def put(self, key, value, ttl):
            raise NotImplementedError
"""

IMPLEMENTATION = """
    from .contract import Store


    class MemoryStore(Store):
        def get(self, key, default):
            return self.items.get(key, default)

        def put(self, key, value, ttl):
            self.items[key] = value
"""


def test_a_method_implementing_a_contract_of_the_codebase_is_no_surface(make_codebase):
    # The signatures of `get` and `put` were chosen by the contract, and a
    # caller learns them there: counting them again in every implementation
    # made each one shallow (the Idioms check flagged an exception hierarchy
    # and a contract's implementations). The contract still counts them once.
    files = {"pkg/__init__.py": "", "pkg/contract.py": CONTRACT, "pkg/memory.py": IMPLEMENTATION}
    found = _detect(make_codebase, files, RuleConfig(depth_budget=100.0))
    assert {v.file for v in found} == {"pkg/contract.py"}
    assert found[0].detail["surface"] == 3 + 4


def test_a_new_public_method_of_a_subclass_is_still_surface(make_codebase):
    # Guard: only what the contract defines is the contract's. A method the
    # subclass adds is a signature its own callers must learn.
    extended = IMPLEMENTATION + "\n        def flush(self, everything):\n            self.items.clear()\n"
    files = {"pkg/__init__.py": "", "pkg/contract.py": CONTRACT, "pkg/memory.py": extended}
    found = _detect(make_codebase, files, RuleConfig(depth_budget=100.0))
    assert [(v.symbol, v.detail["surface"]) for v in found if v.file == "pkg/memory.py"] == [
        ("MemoryStore.flush", 2)
    ]


PROTOCOL = """
    from typing import Protocol


    class SupportsClose(Protocol):
        def close(self, force):
            ...


    class Resource:
        def __init__(self, name):
            self.name = name

        def close(self, force):
            self.closed = force


    def close_all(things):
        for thing in things:
            thing.close(True)
"""


def test_a_protocol_is_a_contract_as_an_abstract_base_is(make_codebase):
    # A Protocol's methods are declarations a class fills in, like abstract
    # methods, and a class implements it by defining its methods without
    # naming it: `typing`'s own example. Judged as an ABC is judged, the
    # structural idiom costs no more surface than the nominal one.
    found = _detect(make_codebase, {"a.py": PROTOCOL}, RuleConfig(depth_budget=100.0))
    assert {v.symbol for v in found} == {"Resource.__init__", "close_all"}
    assert found[0].detail["surface"] == 2 + 2


def test_a_class_implements_a_protocol_only_with_all_of_its_methods(make_codebase):
    # Guard: a `close` on a class that does not satisfy the Protocol is that
    # class's own surface; a name shared by chance is not an implementation.
    wider = PROTOCOL.replace("def close(self, force):\n            ...", "def close(self, force):\n            ...\n\n        def flush(self):\n            ...")
    found = _detect(make_codebase, {"a.py": wider}, RuleConfig(depth_budget=100.0))
    assert {v.symbol for v in found} == {"Resource.__init__", "Resource.close", "close_all"}
