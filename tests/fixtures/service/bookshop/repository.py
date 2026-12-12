"""Where books and orders are kept. In memory: the service is small."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import replace

from .domain import Book, NotFound, Order, OutOfStock


class BookRepository:
    def __init__(self, books: Iterable[Book] = ()) -> None:
        self._books = {book.isbn: book for book in books}

    def get(self, isbn: str) -> Book:
        if isbn not in self._books:
            raise NotFound(f"no book with ISBN {isbn}")
        return self._books[isbn]

    def search(self, text: str, limit: int) -> list[Book]:
        """Books whose title or author contains ``text``, ignoring case, by title."""
        needle = text.casefold()
        found = [
            book
            for book in self._books.values()
            if needle in book.title.casefold() or needle in book.author.casefold()
        ]
        return sorted(found, key=lambda book: book.title)[:limit]

    def take(self, isbn: str, quantity: int) -> None:
        """Take ``quantity`` copies out of stock."""
        book = self.get(isbn)
        if book.stock < quantity:
            raise OutOfStock(f"only {book.stock} of {book.title!r} left")
        self._books[isbn] = replace(book, stock=book.stock - quantity)

    def put_back(self, isbn: str, quantity: int) -> None:
        book = self.get(isbn)
        self._books[isbn] = replace(book, stock=book.stock + quantity)


class OrderRepository:
    def __init__(self) -> None:
        self._orders: dict[int, Order] = {}

    def next_id(self) -> int:
        return len(self._orders) + 1

    def save(self, order: Order) -> None:
        self._orders[order.order_id] = order

    def get(self, order_id: int) -> Order:
        if order_id not in self._orders:
            raise NotFound(f"no order {order_id}")
        return self._orders[order_id]
