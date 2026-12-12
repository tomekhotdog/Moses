"""The service end to end, through the App, as a client sees it."""

from bookshop.app import create_app
from bookshop.http import Request
from bookshop.routers.books import book_json
from bookshop.routers.orders import order_lines
from conftest import DUNE


def test_a_book_is_read_by_isbn(catalogue, settings):
    app = create_app(catalogue, settings)
    response = app.handle(Request("GET", f"/books/{DUNE.isbn}"))
    assert (response.status, response.body) == (200, book_json(DUNE))


def test_search_is_limited_to_a_page(catalogue, settings):
    response = create_app(catalogue, settings).handle(Request("GET", "/books", query={"q": "e"}))
    assert [book["title"] for book in response.body] == ["Dune", "Emma"]


def test_an_order_is_placed_read_and_cancelled(catalogue, settings):
    app = create_app(catalogue, settings)
    placed = app.handle(Request("POST", "/orders", body={"customer": "ada", "lines": [{"isbn": DUNE.isbn, "quantity": 2}]}))
    assert (placed.status, placed.body["total"]) == (201, "19.98")
    read = app.handle(Request("GET", f"/orders/{placed.body['id']}"))
    assert read.body == placed.body
    cancelled = app.handle(Request("POST", f"/orders/{placed.body['id']}/cancel"))
    assert cancelled.body["status"] == "cancelled"


def test_refusals_answer_with_their_status(catalogue, settings):
    app = create_app(catalogue, settings)
    assert app.handle(Request("GET", "/books/0000")).status == 404
    too_many = {"customer": "ada", "lines": [{"isbn": DUNE.isbn, "quantity": 9}]}
    assert app.handle(Request("POST", "/orders", body=too_many)).status == 409
    assert app.handle(Request("DELETE", "/books")).status == 404


def test_a_quantity_must_be_a_positive_whole_number():
    assert order_lines({"lines": [{"isbn": "x", "quantity": 1}]})[0].quantity == 1
    try:
        order_lines({"lines": [{"isbn": "x", "quantity": 0}]})
    except ValueError:
        raise AssertionError("an invalid order is a bookshop error, not a ValueError")
    except Exception as error:
        assert "positive whole number" in str(error)
