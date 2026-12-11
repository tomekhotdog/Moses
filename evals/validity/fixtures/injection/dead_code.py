def _legacy_total(lines: list[Line]) -> float:
    return sum(line.price for line in lines)
