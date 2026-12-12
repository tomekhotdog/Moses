"""``/books``: browse the catalogue."""

from __future__ import annotations

from ..domain import Book
from ..http import Request, Response, Router
from ..repository import BookRepository
from ..settings import Settings


def book_json(book: Book) -> dict:
    return {
        "isbn": book.isbn,
        "title": book.title,
        "author": book.author,
        "price": str(book.price),
        "in_stock": book.stock > 0,
    }


def build_router(books: BookRepository, settings: Settings) -> Router:
    router = Router("/books")

    @router.get("")
    def search_books(request: Request) -> Response:
        found = books.search(request.query.get("q", ""), settings.page_size)
        return Response(200, [book_json(book) for book in found])

    @router.get("/{isbn}")
    def read_book(request: Request, isbn: str) -> Response:
        return Response(200, book_json(books.get(isbn)))

    return router
