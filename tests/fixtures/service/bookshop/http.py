"""The little HTTP surface the service needs: requests, responses, routing.

A stand-in for a web framework with the same shape: handlers are registered
on a Router by method and path template, and the App dispatches a Request to
the first route that matches it.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

Handler = Callable[..., "Response"]


@dataclass(frozen=True)
class Request:
    method: str
    path: str
    body: dict = field(default_factory=dict)
    query: dict = field(default_factory=dict)


@dataclass(frozen=True)
class Response:
    status: int
    body: dict | list


@dataclass(frozen=True)
class Route:
    """A handler and the requests it answers. A template segment in braces,
    such as ``{isbn}``, matches any one path segment and is passed to the
    handler as a keyword argument."""

    method: str
    template: str
    handler: Handler

    def match(self, request: Request) -> dict[str, str] | None:
        """The path parameters when ``request`` is for this route, else ``None``."""
        if request.method != self.method:
            return None
        wanted = self.template.strip("/").split("/")
        given = request.path.strip("/").split("/")
        if len(wanted) != len(given):
            return None
        params = {}
        for pattern, segment in zip(wanted, given):
            if pattern.startswith("{") and pattern.endswith("}"):
                params[pattern[1:-1]] = segment
            elif pattern != segment:
                return None
        return params


class Router:
    """Routes under one path prefix, registered with ``get`` and ``post``."""

    def __init__(self, prefix: str = "") -> None:
        self.prefix = prefix
        self.routes: list[Route] = []

    def get(self, path: str) -> Callable[[Handler], Handler]:
        return self._register("GET", path)

    def post(self, path: str) -> Callable[[Handler], Handler]:
        return self._register("POST", path)

    def _register(self, method: str, path: str) -> Callable[[Handler], Handler]:
        def decorator(handler: Handler) -> Handler:
            self.routes.append(Route(method, self.prefix + path, handler))
            return handler

        return decorator
