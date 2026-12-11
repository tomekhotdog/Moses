def settle(order: "Order", tax_rate: Decimal) -> Decimal:
    """Store the order's total on it, and return it."""
    total = order_total(order.lines, tax_rate)
    order.total = total
    return total
