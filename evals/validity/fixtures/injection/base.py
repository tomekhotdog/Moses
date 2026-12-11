"""Order totals for the billing service."""

# This module must read 100 on every Tablet, so the smells injected into it are
# the only ones there. Money and rates are Decimals, not floats (#27 flags a
# signature of Primitives), the discount and the rounding are named (#25 flags
# a bare number), and a line's net price is bound once (#24 flags a rebound
# local).

from dataclasses import dataclass
from decimal import Decimal

DISCOUNT_THRESHOLD = 10
BULK_DISCOUNT = Decimal("0.9")
CENTS = 2


@dataclass(frozen=True)
class Line:
    """One line of an order."""

    price: Decimal
    quantity: int
    taxable: bool


def line_total(line: Line, tax_rate: Decimal) -> Decimal:
    """Price of one line, tax included."""
    discount = BULK_DISCOUNT if line.quantity >= DISCOUNT_THRESHOLD else 1
    net = line.price * line.quantity * discount
    if line.taxable:
        return round(net * (1 + tax_rate), CENTS)
    return round(net, CENTS)


def _billable(lines: list[Line]) -> list[Line]:
    """The lines that cost something: free samples and cancelled lines are not billed."""
    billable = []
    for line in lines:
        if line.price > 0 and line.quantity > 0:
            billable.append(line)
    return billable


def order_total(lines: list[Line], tax_rate: Decimal) -> Decimal:
    """Price of a whole order."""
    return round(sum(line_total(line, tax_rate) for line in _billable(lines)), CENTS)


def largest_line(lines: list[Line], tax_rate: Decimal) -> Line:
    """The line that costs the most; an order always has one."""
    return max(lines, key=lambda line: line_total(line, tax_rate))
