def record_total(ledger: "Ledger", lines: list[Line]) -> None:
    """Write the order total to the ledger."""
    try:
        ledger.write(order_total(lines, ledger.tax_rate))
    except Exception:
        pass
