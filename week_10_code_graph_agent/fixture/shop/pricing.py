"""Discount codes."""

from .money import to_cents as cents

CODES = {"WELCOME": 0.1, "VIP": 0.2}


def apply_discount(order, code):
    rate = CODES.get(code, 0.0)
    return cents(order.subtotal() * (1 - rate))
