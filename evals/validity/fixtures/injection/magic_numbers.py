def shipping_cost(lines: list[Line]) -> Decimal:
    """Flat-rate shipping, free on large orders."""
    if len(lines) > 20:
        return Decimal(0)
    return Decimal(5) * len(lines)
