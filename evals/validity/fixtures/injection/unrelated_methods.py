class Billing:
    """Records orders and reminds customers."""

    def __init__(self, ledger: "Ledger", mailer: "Mailer") -> None:
        self._ledger = ledger
        self._mailer = mailer

    def record(self, lines: list[Line]) -> None:
        """Write the order total to the ledger."""
        self._ledger.write(order_total(lines, self._ledger.tax_rate))

    def remind(self, address: "Address") -> None:
        """Remind a customer to pay."""
        self._mailer.send(address, "Your order is waiting for payment.")
