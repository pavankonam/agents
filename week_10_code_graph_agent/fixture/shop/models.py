"""Orders and their totals."""

from .money import to_cents


class Order:
    def __init__(self, items):
        self.items = list(items)

    def subtotal(self):
        return sum(price for _, price in self.items)

    def total(self):
        return to_cents(self.subtotal())


class RushOrder(Order):
    FEE_CENTS = 500

    def total(self):
        return super().total() + self.FEE_CENTS
