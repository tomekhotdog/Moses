from decimal import Decimal

from bookshop.domain import OrderLine
from bookshop.pricing import order_total
from conftest import DUNE, EMMA

BOOKS = {DUNE.isbn: DUNE, EMMA.isbn: EMMA}


def test_the_total_is_the_sum_of_the_lines():
    lines = [OrderLine(DUNE.isbn, 2), OrderLine(EMMA.isbn, 1)]
    assert order_total(lines, BOOKS, discount_percent=0) == Decimal("27.48")


def test_a_discount_rounds_half_up_to_the_cent():
    assert order_total([OrderLine(EMMA.isbn, 1)], BOOKS, discount_percent=10) == Decimal("6.75")
    assert order_total([OrderLine(DUNE.isbn, 1)], BOOKS, discount_percent=5) == Decimal("9.49")
