"""#3 and #4 flag code that only hands the call on: a layer that costs a
reader a hop and gives nothing back."""

from __future__ import annotations

from moses.commandments.c03_pass_through import PassThrough
from moses.commandments.c04_layers import Layers
from moses.engine import run

WRAPPER = """
class Repo:
    def __init__(self, db):
        self.db = db

    def get(self, key):
        return self.db.get(key)

    def put(self, key, value):
        return self.db.put(key, value)

    def delete(self, key):
        return self.db.delete(key)


class Service:
    def __init__(self, db):
        self.db = db

    def get(self, key):
        row = self.db.get(key)
        return row.value if row else None
"""


def test_a_pass_through_method_is_flagged_with_its_span(make_codebase):
    codebase = make_codebase({
        "a.py": """
            class Cart:
                def add(self, item):
                    \"\"\"Add an item.\"\"\"
                    return self.items.add(item)

                def total(self):
                    return sum(i.price for i in self.items)
        """,
    })
    found = PassThrough().detect(codebase, PassThrough.RuleConfig())
    assert [(v.symbol, v.reason, v.line, v.end_line) for v in found] == [
        ("Cart.add", "pass_through", 2, 4)
    ]


def test_forwarding_that_the_language_or_a_framework_asks_for_is_left_alone(make_codebase):
    codebase = make_codebase({
        "a.py": """
            class Child(Base):
                def __init__(self, name):
                    super().__init__(name)

                def save(self, row):
                    return super().save(row)

                def __len__(self):
                    return self.items.__len__()

                @property
                def lowered(self):
                    return self.name.lower()

            @register.filter
            def upper(value):
                return value.upper()
        """,
    })
    assert PassThrough().detect(codebase, PassThrough.RuleConfig()) == []


def test_a_class_that_only_forwards_is_flagged_whole(make_codebase):
    codebase = make_codebase({"a.py": WRAPPER})
    found = Layers().detect(codebase, Layers.RuleConfig())
    assert [(v.symbol, v.reason, v.line, v.end_line) for v in found] == [
        ("Repo", "delegation_wrapper", 1, 12)
    ]


def test_nothing_to_look_at_is_not_measured(make_codebase):
    codebase = make_codebase({"a.py": "X = 1\n"})
    assert PassThrough().detect(codebase, PassThrough.RuleConfig()) is None
    assert Layers().detect(codebase, Layers.RuleConfig()) is None


def test_the_duplication_tablet_charges_a_forwarding_class_once(tmp_path):
    # Three pass-through methods inside a wrapper class are the same lines:
    # the Tablet takes the union, the two rows each report their own share.
    (tmp_path / "a.py").write_text(WRAPPER.lstrip("\n"), encoding="utf-8")
    (tablet,) = [t for t in run(tmp_path).tablets if t.name == "Duplication"]
    rows = {row["number"]: row for row in tablet.commandments}
    assert rows[3]["violation_count"] == 3 and rows[4]["violation_count"] == 1
    assert rows[3]["flagged_share"] < rows[4]["flagged_share"] == tablet.flagged_share
