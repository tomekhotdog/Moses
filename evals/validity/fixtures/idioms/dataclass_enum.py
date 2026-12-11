"""A dataclass and an Enum, as the standard library documents them."""

from dataclasses import dataclass, field
from enum import Enum, auto


class Colour(Enum):
    RED = auto()
    GREEN = auto()
    BLUE = auto()


@dataclass
class InventoryItem:
    """Class for keeping track of an item in inventory."""

    name: str
    unit_price: float
    quantity_on_hand: int = 0
    colours: list[Colour] = field(default_factory=list)

    def total_cost(self) -> float:
        return self.unit_price * self.quantity_on_hand
