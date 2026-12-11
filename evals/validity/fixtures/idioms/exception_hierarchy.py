"""An exception hierarchy three levels deep, as libraries declare theirs."""


class PaymentError(Exception):
    """Base class of every error this package raises."""


class GatewayError(PaymentError):
    """The payment gateway could not be reached or answered badly."""


class GatewayTimeout(GatewayError):
    """The gateway did not answer in time."""


class GatewayRejected(GatewayError):
    """The gateway answered with a rejection."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code


class CardError(PaymentError):
    """The card cannot be charged."""


class CardExpired(CardError):
    """The card is past its expiry date."""
