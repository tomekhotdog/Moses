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
        amount = order.amount * rates[order.currency]
        if order.discount:
            if order.discount > 50:
                amount = amount / 2
            else:
                amount = amount - order.discount
        for fee in order.fees:
            if fee.waived:
                continue
            amount += fee.value
        total += amount
    return total, skipped
