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
    sites = {(u.src, u.text): u for u in g.unresolved}
    u = sites[("shop.pricing.apply_discount", "order.subtotal")]
    assert u.kind == "untyped" and u.name == "subtotal" and "parameter with no annotation" in u.reason
    assert "shop.models.Order.subtotal" not in calls(g, "shop.pricing.apply_discount")
    assert g.stats()["unresolved_calls"] == 4 and g.stats()["untyped"] == 2 and g.stats()["dynamic"] == 2


def test_return_annotation_types_the_local():
    """`store = db.connect()` and `connect() -> Store`: store.put is an edge since day 2 (D9)."""
    g = graph()
    assert "shop.db.Store.put" in calls(g, "shop.orders.create_order")
    assert "shop.db.Store.get" in calls(g, "shop.orders.cancel_order")


def test_constructor_types_the_local():
    assert "shop.db.Store.apply" in calls(graph(), "tests.test_orders.test_dynamic_dispatch")


def test_calls_on_builtin_values_are_dropped():
    g = graph()
    texts = {u.text for u in g.unresolved}
    assert not texts & {"self.rows.get", "CODES.get", "rows.values"}   # dict, dict, and Store.rows is {}
    assert g.stats()["builtin_receiver_calls"] == 3


def test_dynamic_calls_name_what_they_may_reach():
    g = graph()
    sites = {u.text: u for u in g.unresolved if u.kind == "dynamic"}
    assert sites["FORMATS[kind]"].targets == ("shop.money.format_price",)
    assert set(sites["getattr(self, op)"].targets) == {
        "shop.db.Store.__init__", "shop.db.Store.apply", "shop.db.Store.get", "shop.db.Store.put"}
    assert "shop.money.format_price" not in calls(g, "shop.money.render")


SNIPPET = {
    "pkg/__init__.py": "",
    "pkg/a.py": (
        "class A:\n    def run(self):\n        return 1\n\n\n"
        "class B(A):\n    pass\n\n\n"
        "def make() -> 'B':\n    return B()\n\n\n"
        "def param(x: A, y):\n    x.run()\n    y.run()\n\n\n"
        "def chain():\n    make().run()\n\n\n"
        "def mixed(flag):\n    v = A() if flag else B()\n    v.run()\n\n\n"
        "def rebound(n):\n    v = A()\n    v = n\n    v.run()\n\n\n"
        "def unknown(o):\n    getattr(o, 'run')()\n"),
}


def test_typing_rules_on_a_snippet():
    g = build(SNIPPET)
    assert calls(g, "pkg.a.param") == {"pkg.a.A.run"}                     # parameter annotation
    assert calls(g, "pkg.a.chain") == {"pkg.a.make", "pkg.a.A.run"}       # string return annotation, inherited
    assert calls(g, "pkg.a.mixed") == {"pkg.a.A", "pkg.a.B", "pkg.a.A.run"}
    left = {(u.src, u.text): u for u in g.unresolved}
    assert left[("pkg.a.param", "y.run")].kind == "untyped"
    assert "assigned from `n`" in left[("pkg.a.rebound", "v.run")].reason   # one untyped binding is enough
    assert left[("pkg.a.unknown", "getattr(o, 'run')")].targets is None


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
    sub = b.call("callers", {"symbol": "shop.models.Order.subtotal"})
    edges = {c["name"] for c in sub["callers"]}
    assert edges != SCENARIOS["callers_subtotal"].expected          # the edges alone miss apply_discount
    assert edges | {p["name"] for p in sub["possible"]} == SCENARIOS["callers_subtotal"].expected

