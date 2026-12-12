"""The application factory: an App wired from Settings and a catalogue."""

from __future__ import annotations

import os
from collections.abc import Iterable

from .domain import Book, BookshopError, InvalidOrder, NotFound, OutOfStock
from .http import Request, Response, Route
from .orders import OrderDesk
from .repository import BookRepository, OrderRepository
from .routers import books as books_router
from .routers import orders as orders_router
from .settings import Settings

STATUS_FOR = {NotFound: 404, OutOfStock: 409, InvalidOrder: 422}


class App:
    def __init__(self, settings: Settings, routes: list[Route]) -> None:
        self.settings = settings
        self._routes = routes

    def handle(self, request: Request) -> Response:
        """The response of the first route matching ``request``; a refused
        request answers with the status its error calls for."""
        for route in self._routes:
            params = route.match(request)
            if params is None:
                continue
            try:
                return route.handler(request, **params)
            except BookshopError as error:
                return Response(STATUS_FOR.get(type(error), 400), {"detail": str(error)})
        return Response(404, {"detail": f"no route for {request.method} {request.path}"})


def create_app(catalogue: Iterable[Book] = (), settings: Settings | None = None) -> App:
    """The service, with ``catalogue`` in stock; settings from the environment unless given."""
    settings = settings or Settings.from_env(os.environ)
    books = BookRepository(catalogue)
    orders = OrderRepository()
    desk = OrderDesk(books, orders, settings)
    routers = [books_router.build_router(books, settings), orders_router.build_router(desk, orders)]
    return App(settings, [route for router in routers for route in router.routes])
