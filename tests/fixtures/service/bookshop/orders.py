"""Placing and cancelling orders: the rules the shop keeps."""

from __future__ import annotations

from dataclasses import replace

from .domain import InvalidOrder, Order, OrderLine, OrderStatus
from .pricing import order_total
from .repository import BookRepository, OrderRepository
from .settings import Settings


class OrderDesk:
    def __init__(self, books: BookRepository, orders: OrderRepository, settings: Settings) -> None:
        self._books = books
        self._orders = orders
        self._settings = settings

    def place(self, customer: str, lines: list[OrderLine], member: bool) -> Order:
        """Take the books out of stock and record the order; members get their discount."""
        if not lines:
            raise InvalidOrder("an order needs at least one line")
        if len(lines) > self._settings.max_order_lines:
            raise InvalidOrder(f"at most {self._settings.max_order_lines} lines per order")
        books = {line.isbn: self._books.get(line.isbn) for line in lines}
        for line in lines:
            self._books.take(line.isbn, line.quantity)
        discount = self._settings.member_discount_percent if member else 0
        order = Order(self._orders.next_id(), customer, tuple(lines), order_total(lines, books, discount))
        self._orders.save(order)
        return order

    def cancel(self, order_id: int) -> Order:
        """Cancel a placed order and put its books back in stock."""
        order = self._orders.get(order_id)
        if order.status is OrderStatus.CANCELLED:
            raise InvalidOrder(f"order {order_id} is already cancelled")
        for line in order.lines:
            self._books.put_back(line.isbn, line.quantity)
        cancelled = replace(order, status=OrderStatus.CANCELLED)
        self._orders.save(cancelled)
        return cancelled
