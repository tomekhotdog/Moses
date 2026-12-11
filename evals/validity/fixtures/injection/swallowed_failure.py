def record_total(ledger, lines: list[Line], tax_rate: float) -> None:
    """Write the order total to the ledger."""
    try:
        ledger.write(order_total(lines, tax_rate))
    except Exception:
        pass
