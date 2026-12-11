"""A ``typing.Protocol`` with two implementations that never name it."""

from typing import Protocol


class SupportsClose(Protocol):
    def close(self) -> None: ...


class Resource:
    def __init__(self, name: str) -> None:
        self.name = name
        self.closed = False

    def close(self) -> None:
        self.closed = True


class Connection:
    def __init__(self, host: str) -> None:
        self.host = host
        self.open = True

    def close(self) -> None:
        self.open = False


def close_all(things: list[SupportsClose]) -> None:
    for thing in things:
        thing.close()
