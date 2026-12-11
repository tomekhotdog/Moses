def settle(orders, rates, taxes, strict):
    total = 0
    skipped = []
    refunds = []
    by_customer = {}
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
            elif order.discount > 10:
                amount = amount * (100 - order.discount) / 100
            else:
                amount = amount - order.discount
        if order.tier == "gold":
            amount = amount * 0.9
        elif order.tier == "silver":
            amount = amount * 0.95
        for fee in order.fees:
            if fee.waived or fee.value <= 0:
                continue
            if fee.percent:
                amount += amount * fee.value / 100
            else:
                amount += fee.value
        if order.shipping == "express":
            amount += 15
        elif order.shipping == "standard" and amount < 50:
            amount += 5
        elif order.shipping == "freight":
            amount += order.weight * 2
        if order.region in taxes:
            rate = taxes[order.region]
            if order.exempt or rate <= 0:
                rate = 0
            amount += amount * rate
        if order.refunded and not order.disputed:
            refunds.append(order)
            amount = -amount
        elif amount < 0:
            amount = 0
        if order.customer not in by_customer:
            by_customer[order.customer] = 0
        by_customer[order.customer] += amount
        total += amount
    return round(total, 2), skipped, refunds, by_customer
