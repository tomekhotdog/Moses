"""``TypedDict`` declarations, as the typing documentation writes them."""

from typing import NotRequired, TypedDict


class Movie(TypedDict):
    title: str
    year: int
    rating: NotRequired[float]


class Review(TypedDict, total=False):
    movie: Movie
    author: str
    text: str


def headline(movie: Movie) -> str:
    return f"{movie['title']} ({movie['year']})"
