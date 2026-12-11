"""#5 flags a public function that makes its caller supply too much: every
required parameter is a decision pushed up instead of handled below. #27
flags a public signature that says nothing about what it takes, or says it in
Primitives. Both judge the signature, so both span the ``def`` statement."""

from __future__ import annotations

from moses.commandments.c05_pull_complexity_down import PullComplexityDown
from moses.commandments.c27_data_over_primitives import DataOverPrimitives


def _run(rule_class, make_codebase, files, **config):
    if isinstance(files, str):
        files = {"a.py": files}
    rule = rule_class()
    found = rule.detect(make_codebase(files), rule.RuleConfig(**config))
    return found if found is None else [(v.reason, v.symbol, v.line, v.end_line, v.detail) for v in found]


# --- #5 -------------------------------------------------------------------


def test_four_required_parameters_are_flagged_on_the_def_statement(make_codebase):
    source = """
        def ship(
            order,
            address,
            carrier,
            insurer,
        ):
            return carrier.send(order, address, insurer)
    """
    assert _run(PullComplexityDown, make_codebase, source) == [
        ("too_many_required", "ship", 1, 6, {"required": 4})
    ]


def test_three_required_parameters_are_within_the_budget(make_codebase):
    # Clean code splits work into small functions of about three parameters:
    # at a Budget of two, #5 ordered the Corpus pairs 2 right and 7 wrong.
    source = "def ship(order, address, carrier):\n    return order\n"
    assert _run(PullComplexityDown, make_codebase, source) == []
    assert len(_run(PullComplexityDown, make_codebase, source.replace("carrier", "carrier, insurer"))) == 1


def test_defaults_are_the_complexity_pulled_down(make_codebase):
    # The callee decided two of the four; the caller supplies only two.
    source = """
        class Shipping:
            def ship(self, order, address, carrier=None, *, express=False):
                return order, address, carrier, express

            def label(self, order, address, carrier, *, express):
                return order, address, carrier, express

            def stamp(self, order, address, carrier=None, *, express):
                return order, address, carrier, express
    """
    assert _run(PullComplexityDown, make_codebase, source) == [
        ("too_many_required", "Shipping.label", 5, 5, {"required": 4})
    ]


def test_the_budget_is_a_rule_config_field(make_codebase):
    source = "def ship(order, address, carrier):\n    return order\n"
    assert _run(PullComplexityDown, make_codebase, source, required_budget=3) == []
    assert len(_run(PullComplexityDown, make_codebase, source, required_budget=2)) == 1


def test_private_and_dunder_functions_are_not_the_public_surface(make_codebase):
    source = """
        class Money:
            def __init__(self, amount, currency, rounding, scale):
                self.amount = amount

        def _convert(amount, currency, rate, scale):
            return amount * rate

        def convert(amount, currency, rate, scale):
            return _convert(amount, currency, rate, scale)
    """
    assert [symbol for _r, symbol, *_ in _run(PullComplexityDown, make_codebase, source)] == ["convert"]


def test_a_closure_is_called_by_its_own_function_not_by_a_caller(make_codebase):
    # A nested function's arguments are supplied by the function around it;
    # nobody outside has to know them.
    source = """
        def ship(order):
            def send(order, address, carrier, insurer):
                return carrier, order, address
            return send(order, order.address, order.carrier, None)

        def label(order, address, carrier, insurer):
            return order
    """
    assert [symbol for _r, symbol, *_ in _run(PullComplexityDown, make_codebase, source)] == ["label"]


def test_an_override_repeats_the_signature_its_base_chose(make_codebase):
    # The base class decided what every operation is handed; charging each
    # of its subclasses again would bill that one decision many times.
    files = {
        "ops/base.py": """
            class Operation:
                def backwards(self, app, editor, old, new):
                    raise NotImplementedError
        """,
        "ops/fields.py": """
            from .base import Operation

            class AddField(Operation):
                def backwards(self, app, editor, old, new):
                    return app

                def forwards(self, app, editor, old, new):
                    return app
        """,
    }
    assert [(v[0], v[1]) for v in _run(PullComplexityDown, make_codebase, files)] == [
        ("too_many_required", "Operation.backwards"),
        ("too_many_required", "AddField.forwards"),
    ]


def test_a_codebase_without_a_public_function_is_not_measured(make_codebase):
    assert _run(PullComplexityDown, make_codebase, "def _f(a, b, c, d):\n    return a\n") is None
    assert _run(PullComplexityDown, make_codebase, "def f(a):\n    return a\n") == []


# --- #27 ------------------------------------------------------------------


def test_a_parameter_without_annotation_is_an_untyped_signature(make_codebase):
    source = """
        from dataclasses import dataclass

        @dataclass
        class Order:
            total: int

        def ship(
            order: Order,
            address,
        ) -> Order:
            return order
    """
    assert _run(DataOverPrimitives, make_codebase, source) == [
        ("untyped_signature", "ship", 7, 10, {"parameters": ["address"]})
    ]


def test_self_cls_args_and_kwargs_need_no_annotation(make_codebase):
    source = """
        class Order:
            total: "Money"

            def ship(self, address: "Address", *args, **kwargs) -> "Order":
                return self

            @classmethod
            def make(cls, address: "Address") -> "Order":
                return cls()
    """
    assert _run(DataOverPrimitives, make_codebase, source) == []


def test_a_fully_annotated_signature_of_primitives_is_flagged(make_codebase):
    source = """
        class Order:
            total: "Money"

        def charge(customer_id: str, amount: float) -> dict:
            return {}

        def refund(order: Order, amount: float) -> Order:
            return order
    """
    # refund: (1 + 0 + 1) / 3 is not below the threshold; charge scores 0.
    assert _run(DataOverPrimitives, make_codebase, source) == [
        ("primitive_signature", "charge", 4, 4, {"domain_score": 0.0, "worst_type": "dict"})
    ]


def test_returns_that_should_be_primitive_do_not_count_against_the_signature(make_codebase):
    source = """
        class Order:
            total: "Money"

            def is_paid(self) -> bool:
                return True

            def count(self) -> int:
                return 1

            def pay(self) -> None:
                return None
    """
    assert _run(DataOverPrimitives, make_codebase, source) == []
    # guard: the same return on another name is a Primitive
    assert [(r, s) for r, s, *_ in _run(DataOverPrimitives, make_codebase, source.replace("is_paid", "paid"))] == [
        ("primitive_signature", "Order.paid")
    ]


def test_private_dunder_and_property_functions_are_not_the_public_surface(make_codebase):
    source = """
        class Order:
            total: "Money"

            def __init__(self, total):
                self._total = total

            def _scaled(self, factor):
                return factor

            @property
            def label(self) -> str:
                return ""

            @label.setter
            def label(self, value):
                pass

            def paid(self, amount) -> bool:
                return True
    """
    assert [(r, s) for r, s, *_ in _run(DataOverPrimitives, make_codebase, source)] == [
        ("untyped_signature", "Order.paid")
    ]


def test_a_closure_is_not_the_public_surface(make_codebase):
    source = """
        def ship(order: "Order") -> "Order":
            def send(carrier):
                return carrier
            return send(order)

        def label(order) -> "Order":
            return order
    """
    assert [(r, s) for r, s, *_ in _run(DataOverPrimitives, make_codebase, source)] == [
        ("untyped_signature", "label")
    ]


def test_a_codebase_without_any_annotation_is_not_measured(make_codebase):
    # As in evaluate: with nothing annotated there is no Slot to score, and a
    # repository that never adopted annotations is not judged on them.
    source = "def ship(order, address):\n    return order\n"
    assert _run(DataOverPrimitives, make_codebase, source) is None
    assert _run(DataOverPrimitives, make_codebase, source + "def label(order) -> str:\n    return ''\n") != []
