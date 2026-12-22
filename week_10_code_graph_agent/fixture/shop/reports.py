"""Daily report."""

import shop.money as m
from shop.db import connect


def daily_report():
    rows = connect().rows
    total = sum(row["price"] for row in rows.values())
    return "total " + m.format_price(total / 100)
