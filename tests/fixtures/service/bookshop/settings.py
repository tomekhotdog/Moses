"""Settings, read once from the environment when the app is created."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    service_name: str = "bookshop"
    page_size: int = 20
    max_order_lines: int = 10
    member_discount_percent: int = 5

    @classmethod
    def from_env(cls, environ: Mapping[str, str]) -> Settings:
        """Settings from ``BOOKSHOP_*`` variables; a missing one keeps its default."""
        defaults = cls()
        return cls(
            service_name=environ.get("BOOKSHOP_NAME", defaults.service_name),
            page_size=_positive(environ, "BOOKSHOP_PAGE_SIZE", defaults.page_size),
            max_order_lines=_positive(environ, "BOOKSHOP_MAX_ORDER_LINES", defaults.max_order_lines),
            member_discount_percent=_positive(environ, "BOOKSHOP_MEMBER_DISCOUNT", defaults.member_discount_percent),
        )


def _positive(environ: Mapping[str, str], key: str, default: int) -> int:
    raw = environ.get(key)
    if raw is None:
        return default
    if not raw.isdigit() or int(raw) < 1:
        raise ValueError(f"{key} must be a positive whole number, not {raw!r}")
    return int(raw)
