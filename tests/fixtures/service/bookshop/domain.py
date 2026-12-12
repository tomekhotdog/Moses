"""The bookshop's vocabulary: books, orders and what can go wrong with them."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from enum import Enum


class OrderStatus(Enum):
    PLACED = "placed"
    CANCELLED = "cancelled"


@dataclass(frozen=True)
class Book:
    isbn: str
    title: str
    author: str
    price: Decimal
    stock: int


@dataclass(frozen=True)
class OrderLine:
    isbn: str
    quantity: int


@dataclass(frozen=True)
class Order:
    order_id: int
    customer: str
    lines: tuple[OrderLine, ...]
    total: Decimal
    status: OrderStatus = OrderStatus.PLACED


class BookshopError(Exception):
    """A request the bookshop cannot honour; the message says why."""


class NotFound(BookshopError):
    pass


class OutOfStock(BookshopError):
    pass


class InvalidOrder(BookshopError):
    pass
