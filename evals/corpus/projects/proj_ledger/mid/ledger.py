"""Simple ledger operations on top of JSON storage."""

import os

from storage import load_records, save_records


def record_transaction(path, source, destination, amount, memo=""):
    """Record a transfer of amount from source to destination."""
    if amount <= 0:
        raise ValueError("amount must be positive")
    records = load_records(path)
    records.append(
        {"source": source, "destination": destination, "amount": amount, "memo": memo}
    )
    save_records(path, records)


def get_balance(path, account):
    records = load_records(path)
    total = 0
    for rec in records:
        if rec["destination"] == account:
            total += rec["amount"]
        if rec["source"] == account:
            total -= rec["amount"]
    return total


def get_history(path, account):
    """Return the records that touch account, oldest first."""
    records = load_records(path)
    result = []
    for rec in records:
        if rec["source"] == account or rec["destination"] == account:
            result.append(rec)
    return result


def account_names(path):
    records = load_records(path)
    names = set()
    for rec in records:
        names.add(rec["source"])
        names.add(rec["destination"])
    return sorted(names)
