"""#28 flags a signature that asks for a concrete class where the Codebase has
contracts to ask for; #29 a class buried under layers of inheritance; #30 a
class or an abstraction that carries no weight. All three match classes by
module and name: two classes called ``Store`` are two classes."""

from __future__ import annotations

import signal
import textwrap

from moses.commandments._ast_helpers import parse_file, statement_lines
from moses.commandments.c28_program_to_interfaces import ProgramToInterfaces
from moses.commandments.c29_composition import Composition
from moses.commandments.c30_pattern_parsimony import PatternParsimony
from moses.tablets import statement_share


def _run(rule_class, make_codebase, files, **config):
    if isinstance(files, str):
        files = {"a.py": files}
    rule = rule_class()
    codebase = make_codebase(files)
    assert all(parse_file(source) is not None for source in codebase.files), "fixture does not parse"
    found = rule.detect(codebase, rule.RuleConfig(**config))
    return found if found is None else [(v.reason, v.symbol, v.line, v.end_line, v.detail) for v in found]


# --- #28 ------------------------------------------------------------------

STORES = """
    from abc import ABC, abstractmethod

    class Store(ABC):
        @abstractmethod
        def get(self, key): ...

    class SqlStore(Store):
        def get(self, key):
            return 1

        def vacuum(self):
            return 2
"""


def test_a_parameter_typed_as_a_concrete_class_is_flagged_on_its_def_statement(make_codebase):
    source = STORES + """
    def handler(
        store: SqlStore,
        fallback: Store,
    ) -> int:
        value = store.get(1)
        return value or fallback.get(1)
"""
    assert _run(ProgramToInterfaces, make_codebase, source) == [
        ("concrete_dependency", "handler", 14, 17, {"parameter": "store", "annotation": "a.SqlStore"})
    ]


def test_optional_and_quoted_annotations_still_name_the_class(make_codebase):
    source = STORES + """
    from typing import Optional

    class Service:
        def one(self, store: "SqlStore"): ...
        def two(self, store: SqlStore | None = None): ...
        def three(self, store: Optional[SqlStore] = None): ...
        def four(self, stores: list[SqlStore]): ...
        def five(self, store: Store | None): ...
"""
    found = _run(ProgramToInterfaces, make_codebase, source)
    assert [symbol for _reason, symbol, *_rest in found] == ["Service.one", "Service.two", "Service.three"]


def test_a_class_of_the_same_name_from_elsewhere_is_not_ours(make_codebase):
    # The retired v2 rule matched the bare name: any `SqlStore` annotation was a violation.
    files = {
        "a.py": STORES,
        "ours.py": "from a import SqlStore, Store\n\ndef f(store: SqlStore, other: Store): ...\n",
        "theirs.py": "from vendor import SqlStore\nfrom a import Store\n\ndef g(store: SqlStore, other: Store): ...\n",
    }
    found = _run(ProgramToInterfaces, make_codebase, files)
    assert [(symbol, detail["annotation"]) for _reason, symbol, _l, _e, detail in found] == [
        ("f", "a.SqlStore")
    ]


def test_data_and_contracts_are_what_a_signature_should_name(make_codebase):
    source = STORES + """
    from dataclasses import dataclass

    @dataclass
    class Order:
        total: int

    class Tiny:
        def only(self):
            return 1

    def process(order: Order, store: Store, tiny: Tiny):
        return order.total
"""
    assert _run(ProgramToInterfaces, make_codebase, source) == []
    # Tiny is neither behaviour nor data until it has two methods
    assert _run(ProgramToInterfaces, make_codebase, source, min_behavior_methods=1) != []


def test_without_contracts_or_without_class_annotations_it_is_not_measured(make_codebase):
    no_contracts = """
        class Repo:
            def get(self, key):
                return 1

            def put(self, key, value):
                return 2

        def handler(repo: Repo):
            return repo.get(1)
    """
    assert _run(ProgramToInterfaces, make_codebase, no_contracts) is None
    unused = STORES + "\n    def handler(store, count: int):\n        return store.get(count)\n"
    assert _run(ProgramToInterfaces, make_codebase, unused) is None
    used = STORES + "\n    def handler(store: Store):\n        return store.get(1)\n"
    assert _run(ProgramToInterfaces, make_codebase, used) == []


# --- #29 ------------------------------------------------------------------

# The #29 fixtures are sized to a Budget of one layer, so that they test how
# depth is followed, whatever default the Benchmark sets.
ONE_LAYER = {"budget": 1.0}

LAYERS = """
    class Base:
        pass

    class Middle(Base):
        pass

    class Leaf(Middle):
        x = 1

    class Deepest(Leaf):
        pass
"""


def test_a_class_more_than_one_layer_below_the_top_is_flagged_on_its_header(make_codebase):
    # The evidence is the `class` statement naming its base, not the body:
    # spanning the class made the share measure the size of deep classes.
    assert _run(Composition, make_codebase, LAYERS, **ONE_LAYER) == [
        ("deep_inheritance", "Leaf", 7, 7, {"depth": 2}),
        ("deep_inheritance", "Deepest", 10, 10, {"depth": 3}),
    ]
    assert [symbol for _r, symbol, *_ in _run(Composition, make_codebase, LAYERS, budget=2.0)] == ["Deepest"]


def test_the_header_runs_from_the_first_decorator_to_the_colon(make_codebase):
    source = LAYERS + """
    @register
    @dataclass_like(
        frozen=True,
    )
    class Wrapped(
        Leaf,
        metaclass=Meta,
    ):  # the colon ends the header
        # a comment before the body
        \"\"\"A docstring.\"\"\"

        x = 1
"""
    found = _run(Composition, make_codebase, source)
    assert found[-1] == ("deep_inheritance", "Wrapped", 13, 20, {"depth": 3})
    codebase = make_codebase({"a.py": source})
    wrapped = [v for v in Composition().detect(codebase, Composition.RuleConfig()) if v.symbol == "Wrapped"]
    assert statement_share(wrapped, codebase.files) == 1 / len(statement_lines(codebase.files[0]))


def test_classes_that_name_each_other_as_bases_do_not_loop(make_codebase):
    # A cycle of bases is an error at import time, but it is text this rule
    # must read without walking round it for ever.
    source = """
        class A(B):
            pass

        class B(A):
            pass

        class D(A):
            pass
    """

    def stuck(signum, frame):
        raise TimeoutError("the walk went round the cycle")

    previous = signal.signal(signal.SIGALRM, stuck)
    signal.alarm(5)
    try:
        found = _run(Composition, make_codebase, source, **ONE_LAYER)
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, previous)
    assert found == [("deep_inheritance", "D", 7, 7, {"depth": 2})]


def test_depth_follows_the_class_that_is_meant_not_its_name(make_codebase):
    # The retired v2 rule keyed classes by bare name: the last `Base` defined won, whichever
    # module it was in, and frameworks' classes counted when a name matched.
    files = {
        "deep.py": LAYERS,
        "flat.py": """
            from framework import Middle

            class Base:
                pass

            class Leaf(Base):
                pass

            class View(Middle):
                pass
        """,
    }
    found = _run(Composition, make_codebase, files, **ONE_LAYER)
    assert [(symbol, detail) for _r, symbol, _l, _e, detail in found] == [
        ("Leaf", {"depth": 2}),
        ("Deepest", {"depth": 3}),
    ]
    assert {v.file for v in Composition().detect(make_codebase(files), Composition.RuleConfig(**ONE_LAYER))} == {
        "deep.py"
    }


def test_exception_hierarchies_and_nested_classes_are_not_judged(make_codebase):
    source = """
        class AppError(Exception):
            pass

        class StoreError(AppError):
            pass

        class MissingKey(StoreError):
            pass

        class Base:
            pass

        class Middle(Base):
            class Options(Base):
                pass

        class Holder:
            class Deep(Middle):
                pass
    """
    assert _run(Composition, make_codebase, source, **ONE_LAYER) == []
    leaf = source + "\n        class Leaf(Middle):\n            pass\n"
    assert _run(Composition, make_codebase, leaf, **ONE_LAYER) != []


def test_a_codebase_without_classes_has_no_inheritance_to_judge(make_codebase):
    assert _run(Composition, make_codebase, "def f():\n    return 1\n") is None
    assert _run(Composition, make_codebase, "class AppError(Exception):\n    pass\n") is None


# --- #30 ------------------------------------------------------------------


def test_a_class_with_one_method_is_a_function_in_disguise(make_codebase):
    source = """
        class Greeter:
            def __init__(self, name):
                self.name = name

            def greet(self):
                return "hi " + self.name

        class Account:
            def __init__(self, owner):
                self.owner = owner

            def deposit(self, amount):
                return amount

            def withdraw(self, amount):
                return -amount
    """
    assert _run(PatternParsimony, make_codebase, source) == [("tiny_class", "Greeter", 1, 6, {"methods": 1})]
    assert _run(PatternParsimony, make_codebase, source, tiny_method_max=2) != [
        ("tiny_class", "Greeter", 1, 6, {"methods": 1})
    ]


def test_a_subclass_is_as_large_as_what_it_inherits(make_codebase):
    # One method is all a subclass shows of itself: a framework hook, a
    # Strategy, one variant among many. Of 890 such "tiny" classes in django,
    # 780 had a base.
    files = {
        "contracts.py": """
            from abc import ABC, abstractmethod

            class Rule(ABC):
                @abstractmethod
                def check(self, text): ...
        """,
        "rules.py": """
            import threading
            from contracts import Rule

            class NoTabs(Rule):
                def check(self, text):
                    return "\\t" not in text

            class Stricter(NoTabs):
                def check(self, text):
                    return text.strip() == text

            class Worker(threading.Thread):
                def run(self):
                    return 1

            class Engine:
                def start(self):
                    return 1

                def stop(self):
                    return 2

            class Turbo(Engine):
                def start(self):
                    return 3

            class Lonely(object):
                def __init__(self, n):
                    self.n = n

                def run(self):
                    return self.n
        """,
    }
    found = _run(PatternParsimony, make_codebase, files)
    assert [(reason, symbol) for reason, symbol, *_ in found] == [
        ("lone_abstraction", "Rule"),
        ("tiny_class", "Lonely"),
    ]


DISGUISED = """
    class Greeter:
        def __init__(self, name, greeting="hi", config=None):
            self.name = name
            self.greeting: str = greeting or config.greeting
            self.loud = False

        def greet(self, other):
            return self.greeting + " " + self.name + other
"""


def _tiny(make_codebase, source):
    return [symbol for reason, symbol, *_ in _run(PatternParsimony, make_codebase, source) if reason == "tiny_class"]


def test_the_shape_flagged_is_a_constructor_that_stores_its_arguments_and_one_method(make_codebase):
    # "Stop writing classes": the arguments wait in `self` for the one call
    # that uses them. greet(name, greeting, other) says the same.
    assert _tiny(make_codebase, DISGUISED) == ["Greeter"]


def test_a_class_without_a_constructor_is_not_that_shape(make_codebase):
    # A namespace of one method, a mixin, a registry: nothing waits in self.
    namespace = """
    class Greeter:
        greeting = "hi"

        def greet(self, other):
            return self.greeting + " " + other
"""
    assert _tiny(make_codebase, namespace) == []
    assert _tiny(make_codebase, DISGUISED) == ["Greeter"]  # guard: with the constructor


def test_a_constructor_that_does_work_is_not_only_storing(make_codebase):
    # The class holds something built once and used many times: a connection,
    # a compiled pattern, a checked value.
    built = DISGUISED.replace('greeting or config.greeting', 'compile(greeting)')
    connected = DISGUISED.replace('greeting or config.greeting', 'config.connect(greeting)')
    assert _tiny(make_codebase, connected) == []
    checked = DISGUISED.replace('self.loud = False', 'if not name:\n                raise ValueError(name)')
    assert _tiny(make_codebase, built) == []
    assert _tiny(make_codebase, checked) == []


def test_another_dunder_makes_it_a_protocol_object(make_codebase):
    # A callable, an iterator, a proxy, a printable value: its dunders are
    # what it is for.
    for dunder in ("__call__", "__iter__", "__getattr__", "__repr__"):
        source = DISGUISED + f"""
        def {dunder}(self, *args):
            return self.name
"""
        assert _tiny(make_codebase, source) == [], dunder


def test_a_method_that_changes_the_instance_keeps_state_after_construction(make_codebase):
    # A counter, a cache, a builder: the object outlives the call that uses it.
    for change in ("self.loud = True", "self.count += 1", "self.seen[other] = 1", "del self.name"):
        source = DISGUISED.replace('return self.greeting', f'{change}\n            return self.greeting')
        assert _tiny(make_codebase, source) == [], change


def test_a_class_a_signature_asks_for_is_a_type_in_use(make_codebase):
    asked = DISGUISED + """
    def welcome(greeter: Greeter, other: str):
        return greeter.greet(other)
"""
    assert _tiny(make_codebase, asked) == []
    unasked = DISGUISED + """
    def welcome(greeter, other: str):
        return greeter.greet(other)
"""
    assert _tiny(make_codebase, unasked) == ["Greeter"]


def test_a_class_others_build_on_is_a_base_not_a_function_in_disguise(make_codebase):
    source = """
        class JsonMixin:
            def to_json(self):
                return str(self.__dict__)

        class Order(JsonMixin):
            def total(self):
                return 1

            def lines(self):
                return []

        class Unused:
            def __init__(self, data):
                self.data = data

            def to_json(self):
                return str(self.data)
    """
    assert [symbol for _r, symbol, *_ in _run(PatternParsimony, make_codebase, source)] == ["Unused"]


def test_a_class_with_no_named_method_is_a_value_a_marker_or_a_protocol_object(make_codebase):
    # Its dunders are what it is for: a value with equality, a sentinel, a
    # descriptor, a callable. None of them is behaviour hidden behind a class.
    source = """
        class Limits:
            def __init__(self, low, high):
                self.low = low
                self.high = high

            def __eq__(self, other):
                return (self.low, self.high) == (other.low, other.high)

        class Unset:
            pass

        class Middleware:
            def __init__(self, app):
                self.app = app

            def __call__(self, scope):
                return self.app(scope)

        class Loader:
            def __init__(self, path):
                self.path = path

            def load(self):
                return open(self.path)
    """
    assert [symbol for _r, symbol, *_ in _run(PatternParsimony, make_codebase, source)] == ["Loader"]


def _with_method(source: str, method: str) -> str:
    """``source`` with ``method``, an already indented block of lines, added
    at its end, so inside the class the source ends with."""
    return source + "\n" + method


def test_a_forwarder_is_not_a_second_method(make_codebase):
    # A method that only hands its arguments to another method on `self`
    # (#3's pass-through) adds no behaviour: the class is as much a function
    # in disguise with it as without it. Counted, it would hide the TinyClass,
    # and deleting the dead forwarder would surface the TinyClass as new.
    forwarders = {
        "returned": "def welcome(self, other):\n            return self.greet(other)\n",
        "called": "def welcome(self, other):\n            self.greet(other)\n",
        "documented": 'def welcome(self, other):\n            """Greets."""\n            return self.greet(other)\n',
        "awaited": "async def welcome(self, other):\n            return await self.greet(other)\n",
        "decorated": "@logged\n        def welcome(self, other):\n            return self.greet(other)\n",
    }
    for kind, forwarder in forwarders.items():
        source = _with_method(DISGUISED, "        " + forwarder)
        found = _run(PatternParsimony, make_codebase, source)
        assert [(reason, symbol, detail) for reason, symbol, _line, _end, detail in found] == [
            ("tiny_class", "Greeter", {"methods": 1})
        ], kind
        assert found[0][3] == len(textwrap.dedent(source).strip("\n").splitlines()), kind  # the whole class


def test_a_second_method_that_does_work_of_its_own_still_counts(make_codebase):
    # Two methods with behaviour of their own are a small class, not a
    # function in disguise. Calling `self.greet` does not make a method a
    # forwarder when it also computes an argument, uses the result, does
    # another step, or forwards to a stored object rather than a method.
    second_methods = {
        "real": "def part(self, other):\n            return self.name + other\n",
        "uses the result": "def shout(self, other):\n            return self.greet(other).upper()\n",
        "computes an argument": "def welcome(self, other):\n            return self.greet(other + '!')\n",
        "another step": "def welcome(self, other):\n            print(other)\n            return self.greet(other)\n",
        "a keyword": "def welcome(self, other):\n            return self.greet(other=other)\n",
        "a stored object": "def upper(self):\n            return self.name.upper()\n",
        "a stored callable": "def welcome(self, other):\n            return self.loud(other)\n",
    }
    for kind, method in second_methods.items():
        assert _tiny(make_codebase, _with_method(DISGUISED, "        " + method)) == [], kind
    assert _tiny(make_codebase, DISGUISED) == ["Greeter"]  # guard: one method is flagged


def test_a_base_that_leaves_its_method_to_subclasses_is_an_abstraction(make_codebase):
    source = """
        class Stream:
            def __init__(self, raw):
                self.raw = raw

            def read(self):
                raise NotImplementedError("subclasses read")

        class Concrete:
            def __init__(self, raw):
                self.raw = raw

            def read(self):
                return self.raw
    """
    assert [symbol for _r, symbol, *_ in _run(PatternParsimony, make_codebase, source)] == ["Concrete"]


def test_subclasses_are_counted_for_the_abstraction_that_is_meant(make_codebase):
    # The retired v2 rule counted every class with a base called `Base`, whichever `Base`.
    files = {
        "one.py": """
            from abc import ABC, abstractmethod

            class Base(ABC):
                @abstractmethod
                def run(self): ...

            class A(Base):
                def run(self): return 1

            class B(Base):
                def run(self): return 2
        """,
        "two.py": """
            from abc import ABC, abstractmethod

            class Base(ABC):
                @abstractmethod
                def go(self): ...

            class C(Base):
                def go(self): return 3
        """,
    }
    found = PatternParsimony().detect(make_codebase(files), PatternParsimony.RuleConfig())
    assert [(v.reason, v.file, v.symbol, v.detail) for v in found] == [
        ("lone_abstraction", "two.py", "Base", {"subclasses": 1})
    ]


def test_an_abstraction_with_one_implementer_or_none_is_speculation(make_codebase):
    source = """
        from abc import ABC, abstractmethod

        class Exporter(ABC):
            @abstractmethod
            def export(self, rows): ...

        class CsvExporter(Exporter):
            def export(self, rows):
                return ",".join(rows)

            def header(self):
                return ""
    """
    assert _run(PatternParsimony, make_codebase, source) == [
        ("lone_abstraction", "Exporter", 3, 5, {"subclasses": 1})
    ]
    second = source + """
        class JsonExporter(Exporter):
            def export(self, rows):
                return str(rows)
    """
    assert _run(PatternParsimony, make_codebase, second) == []
    # an abstraction a signature asks for is in use as a contract (#28's cure)
    asked_for = source + """
        def save(exporter: Exporter):
            return exporter.export([])
    """
    assert _run(PatternParsimony, make_codebase, asked_for) == []


def test_data_types_and_nested_classes_are_not_judged(make_codebase):
    source = """
        from dataclasses import dataclass
        from enum import Enum

        @dataclass
        class Point:
            x: int

        class Colour(Enum):
            RED = 1

        class Form:
            class Meta:
                fields = ["a"]

            def clean(self):
                return 1

            def save(self):
                return 2
    """
    assert _run(PatternParsimony, make_codebase, source) == []
    assert _run(PatternParsimony, make_codebase, "@dataclass\nclass Point:\n    x: int\n") is None


def test_a_method_taking_another_of_its_own_class_depends_on_nothing_new(make_codebase):
    # `merge(self, other: "SqlStore")`: the class already knows itself.
    source = STORES + """
        def merge(self, other: "SqlStore", into: SqlStore | None = None):
            return other

    class Mirror:
        def copy(self, store: SqlStore):
            return store

        def other(self):
            return 1
"""
    found = _run(ProgramToInterfaces, make_codebase, source)
    assert [(symbol, detail["parameter"]) for _reason, symbol, _l, _e, detail in found] == [
        ("Mirror.copy", "store")
    ]
