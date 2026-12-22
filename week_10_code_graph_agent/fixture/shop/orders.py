"""Creating and cancelling orders."""

from . import db
from .models import Order, RushOrder
from .pricing import apply_discount


def create_order(items, code="", rush=False):
    store = db.connect()
    order = RushOrder(items) if rush else Order(items)
    price = apply_discount(order, code)
    order_id = len(store.rows) + 1
    store.put(order_id, {"items": items, "price": price})
    return order_id


def cancel_order(order_id):
    store = db.connect()
    row = store.get(order_id)
    if row is None:
        raise KeyError(order_id)
    row["cancelled"] = True
    return row
