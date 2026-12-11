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
        amount = _priced(order, rates, taxes)
        if order.refunded and not order.disputed:
            refunds.append(order)
            amount = -amount
        elif amount < 0:
            amount = 0
        _credit(by_customer, order.customer, amount)
        total += amount
    return round(total, 2), skipped, refunds, by_customer


def _priced(order, rates, taxes):
    amount = order.amount * rates[order.currency]
    amount = _discounted(order, amount)
    amount = _with_fees(order, amount)
    amount = _shipped(order, amount)
    return _taxed(order, amount, taxes)


def _discounted(order, amount):
    if order.discount > 50:
        amount = amount / 2
    elif order.discount > 10:
        amount = amount * (100 - order.discount) / 100
    elif order.discount:
        amount = amount - order.discount
    if order.tier == "gold":
        return amount * 0.9
    if order.tier == "silver":
        return amount * 0.95
    return amount


def _with_fees(order, amount):
    for fee in order.fees:
        if fee.waived or fee.value <= 0:
            continue
        if fee.percent:
            amount += amount * fee.value / 100
        else:
            amount += fee.value
    return amount


def _shipped(order, amount):
    if order.shipping == "express":
        return amount + 15
    if order.shipping == "standard" and amount < 50:
        return amount + 5
    if order.shipping == "freight":
        return amount + order.weight * 2
    return amount


def _taxed(order, amount, taxes):
    if order.region not in taxes:
        return amount
    rate = taxes[order.region]
    if order.exempt or rate <= 0:
        rate = 0
    return amount + amount * rate


def _credit(by_customer, customer, amount):
    if customer not in by_customer:
        by_customer[customer] = 0
    by_customer[customer] += amount
