"""Gift orders ship with a card."""

from .models import RushOrder


class GiftOrder(RushOrder):
    def __init__(self, items, message):
        super().__init__(items)
        self.message = message
