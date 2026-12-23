"""A tiny key value store."""


class Store:
    def __init__(self):
        self.rows = {}

    def get(self, key):
        return self.rows.get(key)

    def put(self, key, value):
        self.rows[key] = value

    def apply(self, op, *args):
        return getattr(self, op)(*args)


_STORE = None


def connect() -> Store:
    global _STORE
    if _STORE is None:
        _STORE = Store()
    return _STORE
