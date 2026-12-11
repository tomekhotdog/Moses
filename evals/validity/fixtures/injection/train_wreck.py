def charge_customer(order: "Order") -> None:
    """Charge the order's total to its customer's wallet."""
    order.customer.wallet.charge(order_total(order.lines, order.tax_rate))
