"""Persistence and querying for recorded transactions."""

from __future__ import annotations

import json
from dataclasses import asdict
from pathlib import Path

from .models import AccountId, Transaction


class LedgerStore:
    """Append-only store of transactions with balance and history queries.

    Transactions live in memory and are mirrored to a JSON file so a
    ledger can be reopened later; callers never touch the file format.
    """

    def __init__(self, path: Path) -> None:
        """Open the ledger persisted at ``path``, or start an empty one."""
        self._path = path
        self._transactions: list[Transaction] = []
        if path.exists():
            with path.open(encoding="utf-8") as handle:
                self._transactions = [Transaction(**row) for row in json.load(handle)]

    def record(self, transaction: Transaction) -> None:
        """Append ``transaction`` to the ledger and persist it.

        Raises ``ValueError`` if the transaction amount is not positive.
        """
        if transaction.amount <= 0:
            raise ValueError("transaction amount must be positive")
        self._transactions.append(transaction)
        self._save()

    def balance(self, account: AccountId) -> int:
        """Net balance of ``account``: credits received minus debits sent."""
        credit = sum(t.amount for t in self._transactions if t.destination == account)
        debit = sum(t.amount for t in self._transactions if t.source == account)
        return credit - debit

    def history(self, account: AccountId) -> list[Transaction]:
        """All transactions touching ``account``, oldest first."""
        return [t for t in self._transactions if account in (t.source, t.destination)]

    def _save(self) -> None:
        """Mirror the in-memory transactions to the JSON file."""
        with self._path.open("w", encoding="utf-8") as handle:
            json.dump([asdict(t) for t in self._transactions], handle)
