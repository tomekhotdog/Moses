"""Order totals for the billing service."""

from dataclasses import dataclass

DISCOUNT_THRESHOLD = 10


@dataclass(frozen=True)
class Line:
    """One line of an order."""

    price: float
    quantity: int
    taxable: bool


def line_total(line: Line, tax_rate: float) -> float:
    """Price of one line, tax included."""
    net = line.price * line.quantity
    if line.quantity >= DISCOUNT_THRESHOLD:
        net = net * 0.9
    if line.taxable:
        return round(net * (1 + tax_rate), 2)
    return round(net, 2)


def order_total(lines: list[Line], tax_rate: float) -> float:
    """Price of a whole order."""
    return round(sum(line_total(line, tax_rate) for line in lines), 2)


def largest_line(lines: list[Line], tax_rate: float) -> Line:
    """The line that costs the most; an order always has one."""
    return max(lines, key=lambda line: line_total(line, tax_rate))
