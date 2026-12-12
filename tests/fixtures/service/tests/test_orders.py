import pytest

from bookshop.domain import InvalidOrder, OrderLine, OrderStatus, OutOfStock
from bookshop.orders import OrderDesk
from bookshop.repository import BookRepository, OrderRepository


@pytest.fixture
def desk(catalogue, settings):
    return OrderDesk(BookRepository(catalogue), OrderRepository(), settings)


def test_a_member_pays_the_discounted_price(desk):
    order = desk.place("ada", [OrderLine("9780441013593", 1)], member=True)
    assert str(order.total) == "8.99"


def test_an_order_out_of_stock_is_refused(desk):
    with pytest.raises(OutOfStock):
        desk.place("ada", [OrderLine("9780141439587", 2)], member=False)


def test_too_many_lines_are_refused(desk):
    lines = [OrderLine("9780441013593", 1)] * 3
    with pytest.raises(InvalidOrder, match="at most 2"):
        desk.place("ada", lines, member=False)


def test_a_cancelled_order_cannot_be_cancelled_again(desk):
    order = desk.place("ada", [OrderLine("9780141439587", 1)], member=False)
    assert desk.cancel(order.order_id).status is OrderStatus.CANCELLED
    with pytest.raises(InvalidOrder, match="already cancelled"):
        desk.cancel(order.order_id)
