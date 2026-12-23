from shop.api import handle_cancel
from shop.db import Store
from shop.money import render
from shop.orders import create_order


def test_create_then_cancel():
    order_id = create_order([("pen", 2.5)])
    assert handle_cancel({"id": order_id})["cancelled"]


def test_dynamic_dispatch():
    s = Store()
    s.apply("put", 1, "a")
    assert s.apply("get", 1) == "a"
    assert render("price", 2.5) == "$2.50"
