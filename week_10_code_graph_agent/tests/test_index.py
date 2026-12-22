from code_graph_agent.index import build, load_repo, module_name
from code_graph_agent.scenario import SCENARIOS


def graph():
    return build(load_repo())


def calls(g, src):
    return {e.dst for e in g.out(src)}


def test_module_names():
    assert module_name("shop/__init__.py") == "shop"
    assert module_name("shop/models.py") == "shop.models"


def test_alias_import_is_followed():
    assert "shop.money.to_cents" in calls(graph(), "shop.pricing.apply_discount")


def test_relative_module_import_and_attribute_call():
    assert "shop.db.connect" in calls(graph(), "shop.orders.create_order")


def test_module_alias_import():
    assert "shop.money.format_price" in calls(graph(), "shop.reports.daily_report")


def test_self_and_super_follow_the_bases():
    g = graph()
    assert calls(g, "shop.models.Order.total") == {"shop.models.Order.subtotal", "shop.money.to_cents"}
    assert calls(g, "shop.models.RushOrder.total") == {"shop.models.Order.total"}
    # GiftOrder has no __init__ of its own base, super() goes to Order.__init__ through RushOrder
    assert calls(g, "shop.gifts.GiftOrder.__init__") == {"shop.models.Order.__init__"}


def test_class_calls_are_instantiations():
    g = graph()
    kinds = {(e.dst, e.kind) for e in g.out("shop.orders.create_order")}
    assert ("shop.models.Order", "instantiates") in kinds and ("shop.models.RushOrder", "instantiates") in kinds


def test_builtins_are_not_edges_or_unresolved():
    g = graph()
    texts = {u.text for u in g.unresolved}
    assert not texts & {"len", "sum", "list", "int", "round"}


def test_untyped_receivers_are_kept_unresolved_not_guessed():
    g = graph()
    texts = {(u.src, u.text) for u in g.unresolved}
    assert ("shop.orders.create_order", "store.put") in texts
    assert ("shop.pricing.apply_discount", "order.subtotal") in texts
    assert "shop.db.Store.put" not in calls(g, "shop.orders.create_order")
    assert g.stats()["unresolved_calls"] == 7


def test_graph_agrees_with_hand_written_answers():
    """The answers in scenario.py were written by reading the fixture, so this checks the indexer."""
    from code_graph_agent.tools import Workbench
    files = load_repo()
    b = Workbench(build(files), files)
    direct = {c["name"] for c in b.call("callers", {"symbol": "shop.money.to_cents"})["callers"]}
    assert direct == SCENARIOS["callers_to_cents"].expected
    deep = {c["name"] for c in b.call("callers", {"symbol": "shop.db.connect", "depth": 5})["callers"]}
    assert deep == SCENARIOS["impact_connect"].expected
    subs = set(b.call("subclasses", {"symbol": "shop.models.Order"})["subclasses"])
    assert subs == SCENARIOS["subclasses_order"].expected

