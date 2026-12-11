def shipping_total(parcel: Line, duty_rate: float) -> float:
    """Price of one parcel, duty included."""
    amount = parcel.price * parcel.quantity
    if parcel.quantity >= DISCOUNT_THRESHOLD:
        amount = amount * 0.8
    if parcel.taxable:
        return round(amount * (1 + duty_rate), 4)
    return round(amount, 4)
