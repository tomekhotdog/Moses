"""Domain types for the ledger: account identifiers and transactions."""

from __future__ import annotations

from dataclasses import dataclass
from typing import NewType

AccountId = NewType("AccountId", str)
"""Opaque identifier for a ledger account."""


@dataclass(frozen=True)
class Transaction:
    """A single double-entry transfer between two accounts.

    ``amount`` (integer minor units, strictly positive) is debited from
    ``source`` and credited to ``destination``.
    """

    source: AccountId
    destination: AccountId
    amount: int
    memo: str = ""
