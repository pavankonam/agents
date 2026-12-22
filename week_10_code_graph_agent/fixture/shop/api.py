"""HTTP style handlers."""

from .orders import cancel_order, create_order


def handle_create(request):
    return {"id": create_order(request["items"], request.get("code", ""))}


def handle_cancel(request):
    return cancel_order(request["id"])
