def shipping_total(parcel: Line, duty_rate: Decimal) -> Decimal:
    """Price of one parcel, duty included."""
    rebate = BULK_DISCOUNT if parcel.quantity >= DISCOUNT_THRESHOLD else 1
    amount = parcel.price * parcel.quantity * rebate
    if parcel.taxable:
        return round(amount * (1 + duty_rate), CENTS)
    return round(amount, CENTS)
