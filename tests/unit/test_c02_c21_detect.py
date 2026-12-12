"""#2 flags the class that leans on too many other modules; #21 the class
whose methods fall into groups that share nothing. The first cannot be changed
without knowing half the system, the second is two classes under one name."""

from __future__ import annotations

from moses.commandments.c02_loose_coupling import LooseCoupling
from moses.commandments.c21_cohesive_classes import CohesiveClasses


def _coupling(make_codebase, files, **config):
    rule = LooseCoupling()
    return rule.detect(make_codebase(files), rule.RuleConfig(**config))


def _cohesion(make_codebase, source):
    rule = CohesiveClasses()
    found = rule.detect(make_codebase({"a.py": source}), rule.RuleConfig())
    return found if found is None else [(v.reason, v.symbol, v.line, v.end_line, v.detail) for v in found]


def _leaning_on(count: int) -> str:
    names = [f"n{i}" for i in range(count)]
    uses = "".join(f"        {name}()\n" for name in names)
    return f"from lib import {', '.join(names)}\n\nclass Hub:\n    def run(self):\n{uses}"


# --- #2 -------------------------------------------------------------------


def _sites(found):
    return [(v.reason, v.symbol, v.line, v.end_line, v.column, v.detail) for v in found]


def test_a_class_over_the_budget_is_flagged_where_it_uses_its_imports(make_codebase):
    # The Span is the evidence, not the container: charging the whole class
    # made the share measure the size of a few large classes.
    assert _coupling(make_codebase, {"a.py": _leaning_on(14)}, floor=14.0) == []  # at the Budget
    found = _coupling(make_codebase, {"a.py": _leaning_on(15)}, floor=14.0)
    assert _sites(found) == [
        ("high_coupling", "Hub.run", 5 + i, 5 + i, 8, {"cbo": 15, "names": [f"n{i}"]}) for i in range(15)
    ]
    assert _coupling(make_codebase, {"a.py": _leaning_on(14)}, floor=13.0) != []


def test_only_the_statements_that_use_an_import_are_coupling_sites(make_codebase):
    source = """
        import os, sys, json
        from lib import Base, LibError

        class Store(Base):
            path: str = "x"

            def load(self, name: json.JSONDecoder) -> dict:
                cleaned = name.strip()
                try:
                    return json.loads(os.environ[cleaned]) or sys.exit()
                except LibError:
                    return {}
    """
    found = _coupling(make_codebase, {"a.py": source}, floor=4.0)
    assert [(v.symbol, v.line, v.end_line, v.detail["names"]) for v in found] == [
        ("Store", 4, 4, ["Base"]),  # the class statement: its bases
        ("Store.load", 7, 7, ["json"]),  # the def statement: its signature
        ("Store.load", 9, 9, ["LibError"]),  # the handler's type, on the try
        ("Store.load", 10, 10, ["json", "os", "sys"]),
    ]
    assert {v.detail["cbo"] for v in found} == {5}
    assert _coupling(make_codebase, {"a.py": source}, floor=5.0) == []  # guard: at the Budget


def test_coupling_is_counted_per_class_not_per_module(make_codebase):
    # A class nested in another counts toward the class that holds it, but
    # its statements are its own: they are charged when it is flagged itself.
    source = """
        import os, sys, json, re

        class Reader:
            def read(self):
                return json.loads(os.environ["X"])

        class Outer:
            def size(self):
                return os.sep

            class Inner:
                def run(self):
                    return re.compile(sys.argv[1])

        def free():
            return os, sys, json, re
    """
    found = _coupling(make_codebase, {"a.py": source}, floor=1.0)
    assert [(v.symbol, v.line, v.detail) for v in found] == [
        ("Reader.read", 5, {"cbo": 2, "names": ["json", "os"]}),
        ("Outer.size", 9, {"cbo": 3, "names": ["os"]}),
        ("Outer.Inner.run", 13, {"cbo": 2, "names": ["re", "sys"]}),
    ]


def test_the_vocabulary_of_annotations_is_not_coupling(make_codebase):
    # Annotating a class thoroughly must not make it look entangled.
    typed = """
        import typing as t
        from typing import Any, Callable
        from collections.abc import Iterator, Mapping
        from typing_extensions import Self
        from lib import a, b

        class Typed:
            def run(self, f: Callable[..., Any], m: Mapping[str, t.Any]) -> Iterator[Self]:
                return a(b(f, m))
    """
    assert _coupling(make_codebase, {"a.py": typed}, floor=2.0) == []
    assert [(v.line, v.detail) for v in _coupling(make_codebase, {"a.py": typed}, floor=1.0)] == [
        (9, {"cbo": 2, "names": ["a", "b"]})
    ]


def test_without_a_class_there_is_no_coupling_to_judge(make_codebase):
    assert _coupling(make_codebase, {"a.py": "import os\n\ndef f():\n    return os.sep\n"}) is None


# --- #21 ------------------------------------------------------------------

TWO_CLASSES_IN_ONE = """
    class Account:
        def __init__(self):
            self.balance = 0
            self.log = []

        def deposit(self, amount):
            self.balance += amount

        def withdraw(self, amount):
            self.balance -= amount

        def note(self, line):
            self.log.append(line)

        def notes(self):
            return list(self.log)
"""


def test_a_class_whose_methods_share_nothing_is_flagged_whole(make_codebase):
    assert _cohesion(make_codebase, TWO_CLASSES_IN_ONE) == [
        ("low_cohesion", "Account", 1, 16, {"components": 2})
    ]


def test_methods_tied_by_state_or_by_a_call_are_one_class(make_codebase):
    tied = TWO_CLASSES_IN_ONE + "\n        def audit(self):\n            self.note(self.balance)\n"
    assert _cohesion(make_codebase, tied) == []


def test_reading_a_property_or_handing_a_method_on_ties_them(make_codebase):
    # The retired v2 rule only followed `self.m()`: a property read, or a bound method passed as
    # a callback, left the two methods in separate components.
    source = """
        class Job:
            @property
            def name(self):
                return self._name.strip()

            def label(self):
                return self.name.upper()

            def start(self, pool):
                pool.submit(self.on_done)

            def on_done(self):
                return self.label()
    """
    assert _cohesion(make_codebase, source) == []
    untied = source.replace("pool.submit(self.on_done)", "pool.submit(self.queue)")
    assert _cohesion(make_codebase, untied) == [("low_cohesion", "Job", 1, 13, {"components": 2})]


def test_only_methods_that_can_hold_instance_state_are_counted(make_codebase):
    # Dunders, static and class methods and stubs are not part of the graph:
    # counting them made every class with a `__repr__` and a hook incohesive.
    source = """
        class Parser:
            def __init__(self, text):
                self.text = text

            def __repr__(self):
                return "Parser"

            @staticmethod
            def clean(text):
                return text.strip()

            @classmethod
            def empty(cls):
                return cls("")

            def visit(self, node):
                raise TypeError("a Parser does not visit")

            def close(self):
                pass

            def hook(self):
                \"\"\"Called before parsing.\"\"\"

            def tokens(self):
                return self.text.split()

            def lines(self):
                return self.text.splitlines()
    """
    assert _cohesion(make_codebase, source) == []
    split = source.replace("self.text.splitlines()", "self.other.splitlines()")
    assert _cohesion(make_codebase, split) == [("low_cohesion", "Parser", 1, 29, {"components": 2})]


INCOHESIVE_BODY = """
            def a(self):
                return self.x + 1

            def b(self):
                return self.y + 1
"""


def test_classes_whose_cohesion_cannot_be_read_from_their_text_are_not_judged(make_codebase):
    source = f"""
        from abc import ABC, abstractmethod
        from dataclasses import dataclass
        from typing import Generic, Protocol, TypeVar

        T = TypeVar("T")

        class Plain:{INCOHESIVE_BODY}
        class Rooted(object):{INCOHESIVE_BODY}
        class Boxed(Generic[T]):{INCOHESIVE_BODY}
        class Child(Plain):  # state and methods of Plain are invisible here
{INCOHESIVE_BODY}
        class Framework(SomeBase):{INCOHESIVE_BODY}
        @dataclass
        class Record:{INCOHESIVE_BODY}
        class Contract(ABC):{INCOHESIVE_BODY}
        class Shape(Protocol):{INCOHESIVE_BODY}
        class Outer:
            def only(self):
                return 1

            class Nested:{INCOHESIVE_BODY.replace(chr(10) + "    ", chr(10) + "        ")}
        def factory():
            class Local:{INCOHESIVE_BODY.replace(chr(10) + "    ", chr(10) + "        ")}
            return Local
    """
    found = _cohesion(make_codebase, source)
    assert [symbol for _reason, symbol, *_rest in found] == ["Plain", "Rooted", "Boxed"]


SPLIT = """
    class Report:
        def rows(self):
            return self.data.rows()

        def title(self):
            return self.meta.title()
"""
FLAGGED = [("low_cohesion", "Report", 1, 6, {"components": 2})]


def _with_method(method: str, base: str = SPLIT, lines: int = 0):
    return base + "\n" + "".join(f"        {line}\n" for line in method.strip().split("\n"))


def test_a_method_that_never_touches_the_instance_is_not_a_group_of_its_own(make_codebase):
    # It is a static method in all but name: a hook returning a constant, a
    # pure helper. One of those does not make a class two classes.
    assert _cohesion(make_codebase, SPLIT) == FLAGGED
    cohesive = SPLIT.replace("self.meta", "self.data")
    helper = "def scale(self, value):\n    return value * 2"
    assert _cohesion(make_codebase, _with_method(helper, cohesive)) == []
    own_state = "def scale(self, value):\n    return value * self.factor"
    assert _cohesion(make_codebase, _with_method(own_state, cohesive)) == [
        ("low_cohesion", "Report", 1, 9, {"components": 2})
    ]


def test_a_method_that_uses_the_instance_whole_is_tied_to_everything(make_codebase):
    # What `render(self)`, `self[key]`, `for x in self` or a returned `self`
    # reach cannot be read here, so nothing can be said to be apart from it.
    for body in ("return render(self)", "return self[0]", "return [x for x in self]", "return self"):
        opaque = f"def whole(self):\n    {body}"
        assert _cohesion(make_codebase, _with_method(opaque)) == [], body


def test_an_attribute_reached_by_its_name_in_a_string_is_that_attribute(make_codebase):
    by_name = SPLIT.replace("self.meta.title()", 'getattr(self, "data", None)')
    assert _cohesion(make_codebase, by_name) == []
    other = SPLIT.replace("self.meta.title()", 'getattr(self, "meta", None)')
    assert _cohesion(make_codebase, other) == FLAGGED
    computed = SPLIT.replace("self.meta.title()", "getattr(self, self.kind)")
    assert _cohesion(make_codebase, computed) == []  # any attribute: cannot be seen


def test_a_plain_accessor_stands_for_its_attribute(make_codebase):
    # `next` below is the attribute `_next` with a property in front of it. As
    # a method of its own it made requests' Response two components.
    accessors = """
        @property
        def next(self):
            \"\"\"The next page.\"\"\"
            return self._next

        @next.setter
        def next(self, value):
            self._next = value

        def get_owner(self):
            return self._owner
    """
    cohesive = SPLIT.replace("self.meta", "self.data")
    source = cohesive + accessors
    assert _cohesion(make_codebase, source) == []
    computed = source.replace("return self._next", "return self._next or self._first")
    assert [detail for *_rest, detail in _cohesion(make_codebase, computed)] == [{"components": 2}]
    # and whoever reads the accessor reads the attribute
    through = SPLIT.replace("self.data", "self.next").replace("self.meta", "self._next")
    assert _cohesion(make_codebase, through + accessors) == []


def test_a_base_class_that_leaves_methods_to_its_subclasses_is_an_abstraction(make_codebase):
    # django's Base* classes: the methods meet in state the subclass brings.
    abstract = _with_method("def render(self):\n    raise NotImplementedError('subclasses must render')")
    assert _cohesion(make_codebase, abstract) is None
    assert _cohesion(make_codebase, SPLIT) == FLAGGED


def test_a_class_with_fewer_than_two_instance_methods_is_not_judged(make_codebase):
    source = """
        class One:
            def __init__(self):
                self.x = 1

            def only(self):
                return self.x

        class Constants:
            A = 1
    """
    assert _cohesion(make_codebase, source) is None


def test_attributes_the_constructor_derives_from_one_argument_are_one_state(make_codebase):
    # `height` and `width` are facets of `rows`: a method reading the rows and
    # one reading the size are about the same thing. LCOM4 leaves the
    # constructor out, and so called this Grid two classes.
    grid = """
        class Grid:
            def __init__(self, rows):
                cleaned = [row.strip() for row in rows]
                self._rows = cleaned
                self.height = len(rows)
                self.width: int = len(cleaned[0]) if cleaned else 0

            def contains(self, point):
                return 0 <= point.row < self.height and 0 <= point.col < self.width

            def at(self, point):
                return self._rows[point.row][point.col]
    """
    assert _cohesion(make_codebase, grid) == []


def test_attributes_built_from_different_arguments_or_from_nothing_stay_apart(make_codebase):
    source = """
        class Service:
            def __init__(self, store, mailer):
                self.store = store
                self.mailer = mailer
                self.sent = Counter()
                self.saved = Counter()

            def save(self, item):
                self.store.put(item)

            def send(self, message):
                self.mailer.send(message)

            def count_sent(self):
                return self.sent.total()

            def count_saved(self):
                return self.saved.total()
    """
    assert [detail for *_rest, detail in _cohesion(make_codebase, source)] == [{"components": 4}]


def test_attributes_taken_from_one_argument_s_attributes_stay_apart(make_codebase):
    # `cfg.db` and `cfg.mail` are two things the configuration carries, not
    # two facets of one: the class is as split as with `__init__(db, mail)`.
    source = """
        class Notifier:
            def __init__(self, cfg):
                self.db = cfg.db
                self.mail = cfg.mail

            def query(self, sql):
                return self.db.run(sql)

            def notify(self, message):
                return self.mail.send(message)
    """
    assert _cohesion(make_codebase, source) == [("low_cohesion", "Notifier", 1, 10, {"components": 2})]
    by_argument = source.replace("(self, cfg)", "(self, db, mail)").replace("cfg.db", "db").replace("cfg.mail", "mail")
    assert _cohesion(make_codebase, by_argument) == [("low_cohesion", "Notifier", 1, 10, {"components": 2})]


def test_the_argument_itself_or_a_call_over_it_is_one_state(make_codebase):
    source = """
        class Text:
            def __init__(self, text, rows):
                self.raw = text
                self.folded = text.lower()
                self.rows = tuple(rows)
                self.count = len(rows)

            def find(self, word):
                return self.folded.find(word)

            def show(self):
                return self.raw

            def first(self):
                return self.rows[0]

            def size(self):
                return self.count
    """
    assert [detail for *_rest, detail in _cohesion(make_codebase, source)] == [{"components": 2}]
    tied = source.replace("tuple(rows)", "tuple(rows) + (text,)")
    assert _cohesion(make_codebase, tied) == []


def test_a_method_that_only_raises_is_a_stub_even_when_it_names_state(make_codebase):
    # `visit` refuses to work; the attribute in its message does not make it
    # a group of methods of its own.
    source = """
        class Parser:
            def __init__(self, text):
                self.text = text

            def tokens(self):
                return self.text.split()

            def lines(self):
                return self.text.splitlines()

            def visit(self, node):
                raise TypeError(self.kind)
    """
    assert _cohesion(make_codebase, source) == []
    working = source.replace("raise TypeError(self.kind)", "return node, self.kind")
    assert _cohesion(make_codebase, working) == [("low_cohesion", "Parser", 1, 12, {"components": 2})]
