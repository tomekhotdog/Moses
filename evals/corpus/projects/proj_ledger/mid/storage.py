"""JSON file storage helpers for ledger records."""

import json
import os.path


def load_records(path):
    """Load the list of record dicts at path (empty list if absent)."""
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


def save_records(path, records):
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(records, handle)
