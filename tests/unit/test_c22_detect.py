"""#22 flags the call that reaches through an object into its parts and their
parts: the caller then depends on the shape of things it was never handed."""

from __future__ import annotations

from moses.commandments.c22_law_of_demeter import LawOfDemeter


def _found(make_codebase, files):
    if isinstance(files, str):
        files = {"a.py": files}
    rule = LawOfDemeter()
    found = rule.detect(make_codebase(files), rule.RuleConfig())
    return found if found is None else [(v.reason, v.symbol, v.line, v.end_line, v.detail) for v in found]


def test_a_call_two_objects_away_is_flagged_on_its_own_lines(make_codebase):
    source = """
        class Checkout:
            def pay(self, order):
                order.customer.wallet.charge(
                    order.total,
                )
                order.customer.notify()
                return order.total()
    """
    assert _found(make_codebase, source) == [
        ("deep_chain", "Checkout.pay", 3, 5, {"depth": 2, "chain": "order.customer.wallet.charge"})
    ]


def test_every_deep_call_is_flagged_even_inside_another(make_codebase):
    source = """
        def f(a, e):
            return a.b.c.d(e.f.g.h.i())

        x = f.g.h.i()
    """
    assert _found(make_codebase, source) == [
        ("deep_chain", "f", 2, 2, {"depth": 2, "chain": "a.b.c.d"}),
        ("deep_chain", "f", 2, 2, {"depth": 3, "chain": "e.f.g.h.i"}),
        ("deep_chain", "", 4, 4, {"depth": 2, "chain": "f.g.h.i"}),
    ]


def test_a_path_into_an_imported_module_is_not_reaching_through_objects(make_codebase):
    source = """
        import os
        import xml.etree.ElementTree as ET
        from django.db import models

        def f(node, path):
            os.path.sep.join(path)
            ET.x.y.parse(path)
            models.fields.related.resolve(node)
            return node.parent.owner.name()
    """
    assert [detail["chain"] for *_rest, detail in _found(make_codebase, source)] == [
        "node.parent.owner.name"
    ]


def test_a_fluent_chain_is_built_to_be_chained(make_codebase):
    source = """
        def f(query, report):
            query.builder.with_limit.run()
            query.options.copy.run()
            return report.page.header.render()
    """
    assert [detail["chain"] for *_rest, detail in _found(make_codebase, source)] == [
        "report.page.header.render"
    ]


def test_a_codebase_without_a_call_is_not_measured(make_codebase):
    assert _found(make_codebase, "X = 1\n") is None
    assert _found(make_codebase, "X = len('a')\n") == []


def test_a_path_through_a_class_of_this_file_is_naming_not_reaching(make_codebase):
    # `Colour.RED.value.upper()` walks a namespace the file itself defines;
    # no object was handed over whose inside is being explored.
    source = """
        import enum

        class Colour(enum.Enum):
            RED = "red"

        class Settings:
            class Paths:
                root = "/srv"

        def f(colour):
            Colour.RED.value.paint()
            Settings.Paths.root.resolve()
            return colour.RED.value.paint()
    """
    assert [detail["chain"] for *_rest, detail in _found(make_codebase, source)] == [
        "colour.RED.value.paint"
    ]


def test_a_method_of_a_plain_value_at_the_end_is_not_reaching_through_objects(make_codebase):
    # `self._r.headers.get("Host")` reads a value two attributes away and asks
    # a dict, a str or a list for something: what is called is the value's,
    # not a part of a part's behaviour. 18 of 35 sampled hits were such tails.
    source = """
        def f(self, request, order):
            self._r.headers.get("Host")
            request.url.query.decode("ascii")
            request.form.data.items()
            order.lines.items.append(1)
            order.meta.name.strip().lower()
            "-".join(order.meta.parts.split())
            return order.customer.wallet.charge()
    """
    assert [detail["chain"] for *_rest, detail in _found(make_codebase, source)] == [
        "order.customer.wallet.charge"
    ]
    reached = source.replace(".get(", ".fetch(").replace(".decode(", ".parse(")
    assert [detail["chain"] for *_rest, detail in _found(make_codebase, reached)] == [
        "self._r.headers.fetch",
        "request.url.query.parse",
        "order.customer.wallet.charge",
    ]
