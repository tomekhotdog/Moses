"""``/orders``: place, read and cancel orders."""

from __future__ import annotations

from ..domain import InvalidOrder, Order, OrderLine
from ..http import Request, Response, Router
from ..orders import OrderDesk
from ..repository import OrderRepository


def order_json(order: Order) -> dict:
    return {
        "id": order.order_id,
        "customer": order.customer,
        "lines": [{"isbn": line.isbn, "quantity": line.quantity} for line in order.lines],
        "total": str(order.total),
        "status": order.status.value,
    }


def order_lines(body: dict) -> list[OrderLine]:
    """The lines of an order request; a quantity must be a positive whole number."""
    lines = [OrderLine(item["isbn"], item["quantity"]) for item in body.get("lines", [])]
    if any(not isinstance(line.quantity, int) or line.quantity < 1 for line in lines):
        raise InvalidOrder("every quantity must be a positive whole number")
    return lines


def build_router(desk: OrderDesk, orders: OrderRepository) -> Router:
    router = Router("/orders")

    @router.post("")
    def place_order(request: Request) -> Response:
        body = request.body
        order = desk.place(body["customer"], order_lines(body), bool(body.get("member")))
        return Response(201, order_json(order))

    @router.get("/{order_id}")
    def read_order(request: Request, order_id: str) -> Response:
        return Response(200, order_json(orders.get(int(order_id))))

    @router.post("/{order_id}/cancel")
    def cancel_order(request: Request, order_id: str) -> Response:
        return Response(200, order_json(desk.cancel(int(order_id))))

    return router
