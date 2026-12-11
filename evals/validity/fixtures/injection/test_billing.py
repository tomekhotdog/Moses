"""The test of the injection base: with it, the base reads 100 on Tests too."""

from decimal import Decimal

from billing import Line, order_total


def test_an_order_bills_only_lines_that_cost_something():
    free, paid = Line(Decimal("0"), 1, True), Line(Decimal("2"), 1, True)
    assert order_total([free, paid], Decimal("0.5")) == Decimal("3.00")
