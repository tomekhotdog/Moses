"""Print a demo catalogue as JSON; a developer convenience, not the service."""

import json
import sys

DEMO = [
    {"isbn": "9780000000001", "title": "Demo One", "author": "A. Writer", "price": "9.99", "stock": 3},
    {"isbn": "9780000000002", "title": "Demo Two", "author": "B. Writer", "price": "14.50", "stock": 0},
]

if __name__ == "__main__":
    try:
        json.dump(DEMO, sys.stdout, indent=2)
    except Exception:
        pass
