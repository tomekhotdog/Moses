"""What an order costs."""

from __future__ import annotations

from collections.abc import Iterable
from decimal import ROUND_HALF_UP, Decimal

from .domain import Book, OrderLine

CENT = Decimal("0.01")


def order_total(lines: Iterable[OrderLine], books: dict[str, Book], discount_percent: int) -> Decimal:
    """The price of ``lines`` with ``discount_percent`` off, rounded to the cent."""
    subtotal = sum((books[line.isbn].price * line.quantity for line in lines), Decimal(0))
    discounted = subtotal * (100 - discount_percent) / 100
    return discounted.quantize(CENT, rounding=ROUND_HALF_UP)
