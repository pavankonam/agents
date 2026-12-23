"""Questions about the fixture repository with answers written by hand (D5).

The expected names were worked out by reading the fixture, not by asking the
graph, so the tests can check the indexer against them.
"""

from __future__ import annotations

from dataclasses import dataclass

from .index import Graph
from .tools import resolve_symbol


@dataclass(frozen=True)
class Scenario:
    name: str
    question: str
    expected: frozenset[str]
    why: str           # what makes the question hard with file tools alone

    def verdict(self, graph: Graph, finished: dict | None) -> dict:
        given = (finished or {}).get("answer", [])
        named, unknown = set(), []
        for a in given:
            node, err = resolve_symbol(graph, a)
            if node is None:
                unknown.append({"name": a, "rule": "A1", "why": err["rule"]})
            else:
                named.add(node.qname)
        missing = sorted(self.expected - named)
        extra = sorted(named - self.expected)
        return {"passed": finished is not None and not missing and not extra and not unknown,
                "finished": finished is not None, "missing": missing, "extra": extra, "unknown": unknown,
                "given": list(given)}


SCENARIOS = {s.name: s for s in [
    Scenario("callers_to_cents",
             "Which functions or methods in this repository call shop.money.to_cents directly?",
             frozenset({"shop.money.format_price", "shop.models.Order.total", "shop.pricing.apply_discount"}),
             "pricing.py imports it as `cents`, so a search for the name finds only the import line"),
    Scenario("impact_connect",
             "If shop.db.connect changes, which functions could be affected? List every function or method "
             "that calls it, directly or through other functions, including tests.",
             frozenset({"shop.orders.create_order", "shop.orders.cancel_order", "shop.reports.daily_report",
                        "shop.api.handle_create", "shop.api.handle_cancel",
                        "tests.test_orders.test_create_then_cancel"}),
             "three levels of callers across four files, and reports.py imports connect by name"),
    Scenario("subclasses_order",
             "Which classes inherit from shop.models.Order, directly or indirectly?",
             frozenset({"shop.models.RushOrder", "shop.gifts.GiftOrder"}),
             "GiftOrder names RushOrder as its base, so a search for '(Order)' misses it"),
    Scenario("callers_subtotal",
             "Which functions or methods in this repository call shop.models.Order.subtotal directly?",
             frozenset({"shop.models.Order.total", "shop.pricing.apply_discount"}),
             "apply_discount calls it on a parameter with no annotation, so the graph lists it only as possible"),
]}
