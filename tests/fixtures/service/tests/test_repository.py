import pytest

from bookshop.domain import NotFound, OutOfStock
from bookshop.repository import BookRepository, OrderRepository


def test_search_matches_title_or_author_ignoring_case(catalogue):
    books = BookRepository(catalogue)
    assert [book.title for book in books.search("AUSTEN", limit=5)] == ["Emma"]
    assert [book.title for book in books.search("", limit=1)] == ["Dune"]


def test_taking_more_than_the_stock_is_refused_and_leaves_it(catalogue):
    books = BookRepository(catalogue)
    with pytest.raises(OutOfStock):
        books.take("9780141439587", 2)
    assert books.get("9780141439587").stock == 1


def test_stock_taken_and_put_back_is_restored(catalogue):
    books = BookRepository(catalogue)
    books.take("9780441013593", 2)
    books.put_back("9780441013593", 2)
    assert books.get("9780441013593").stock == 3


def test_an_unknown_order_is_not_found():
    with pytest.raises(NotFound):
        OrderRepository().get(7)
