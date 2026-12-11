def settle(orders, rates, strict):
    total = 0
    skipped = []
    for order in orders:
        if order.cancelled:
            continue
        if order.currency not in rates:
            if strict:
                raise KeyError(order.currency)
            skipped.append(order)
            continue
        total += _priced(order, rates)
    return total, skipped


def _priced(order, rates):
    amount = order.amount * rates[order.currency]
    amount = _discounted(order, amount)
    return amount + _fees(order)


def _discounted(order, amount):
    if not order.discount:
        return amount
    if order.discount > 50:
        return amount / 2
    return amount - order.discount


def _fees(order):
    total = 0
    for fee in order.fees:
        if fee.waived:
            continue
        total += fee.value
    return total
