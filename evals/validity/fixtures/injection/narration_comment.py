def cheapest_price(lines: list[Line]) -> float:
    """The lowest unit price on the order."""
    prices = [line.price for line in lines]
    # Return the min of the prices
    return min(prices)
