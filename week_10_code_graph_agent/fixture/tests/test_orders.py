from shop.api import handle_cancel
from shop.orders import create_order


def test_create_then_cancel():
    order_id = create_order([("pen", 2.5)])
    assert handle_cancel({"id": order_id})["cancelled"]
