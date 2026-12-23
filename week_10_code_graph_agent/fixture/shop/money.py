"""Money helpers."""


def to_cents(amount):
    return int(round(amount * 100))


def format_price(amount):
    return f"${to_cents(amount) / 100:.2f}"


FORMATS = {"price": format_price}


def render(kind, amount):
    return FORMATS[kind](amount)
