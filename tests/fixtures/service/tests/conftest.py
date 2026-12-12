from decimal import Decimal

import pytest

from bookshop.domain import Book
from bookshop.settings import Settings

DUNE = Book("9780441013593", "Dune", "Frank Herbert", Decimal("9.99"), stock=3)
EMMA = Book("9780141439587", "Emma", "Jane Austen", Decimal("7.50"), stock=1)


@pytest.fixture
def catalogue() -> list[Book]:
    return [DUNE, EMMA]


@pytest.fixture
def settings() -> Settings:
    return Settings(page_size=10, max_order_lines=2, member_discount_percent=10)
