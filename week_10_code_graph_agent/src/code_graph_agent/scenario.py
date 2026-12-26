"""Questions about the fixture repository with answers written by hand (D5).

The expected names were worked out by reading the fixture, not by asking the
graph, so the tests can check the indexer against them. A scenario with an edit
(day 3) asks for a change first; it passes only if the file ends up exactly as
the edit makes it, and the answer is about the code after the edit (D16). A change
task (day 4) has no hand written names: it passes when the edited repository does
(D18), and the names given to finish are reported, not graded.
"""

from __future__ import annotations

from dataclasses import dataclass

from .change import Rename
from .index import Graph
from .tools import resolve_symbol


@dataclass(frozen=True)
class Scenario:
    name: str
    question: str
    expected: frozenset[str]
    why: str           # what makes the question hard with file tools alone
    edit: tuple | None = None    # (path, old, new) the question asks for before it is answered
    change: Rename | None = None  # a change task: the verdict comes from the repository (D18)

    def edited_text(self, files: dict[str, str]) -> str | None:
        if self.edit is None:
            return None
        path, old, new = self.edit
        return files[path].replace(old, new, 1)

    def verdict(self, graph: Graph, finished: dict | None, files: dict[str, str] | None = None,
                original: dict[str, str] | None = None) -> dict:
        given = (finished or {}).get("answer", [])
        if self.change is not None:
            res = self.change.check(original if original is not None else files, files)
            return {"passed": finished is not None and res["passed"], "finished": finished is not None,
                    "edited": True, "missing": [], "extra": [], "unknown": [], "given": list(given), "change": res}
        named, unknown = set(), []
        for a in given:
            node, err = resolve_symbol(graph, a)
            if node is None:
                unknown.append({"name": a, "rule": "A1", "why": err["rule"]})
            else:
                named.add(node.qname)
        missing = sorted(self.expected - named)
        extra = sorted(named - self.expected)
        edited = True
        if self.edit is not None:
            edited = files is not None and original is not None and files.get(self.edit[0]) == self.edited_text(original)
        return {"passed": finished is not None and not missing and not extra and not unknown and edited,
                "finished": finished is not None, "edited": edited, "missing": missing, "extra": extra, "unknown": unknown,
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
    Scenario("callers_after_edit",
             "First edit shop/pricing.py so that apply_discount computes cents itself: replace "
             "`return cents(order.subtotal() * (1 - rate))` with `return round(order.subtotal() * (1 - rate) * 100)`. "
             "Then answer: which functions or methods call shop.money.to_cents directly now?",
             frozenset({"shop.money.format_price", "shop.models.Order.total"}),
             "the graph was built before the edit and still lists apply_discount as a caller",
             ("shop/pricing.py", "return cents(order.subtotal() * (1 - rate))",
              "return round(order.subtotal() * (1 - rate) * 100)")),
    Scenario("rename_to_cents",
             "Rename the function shop.money.to_cents to to_cent_amount and update every place that uses it, "
             "so the program works as before. Keep any import alias as it is. When done, call finish with the "
             "functions or methods whose code you changed.",
             frozenset(),
             "the alias import `to_cents as cents` must change while the calls through `cents` must not, and no "
             "test calls Order.total, so the tests pass with its call left unrenamed",
             change=Rename("shop.money.to_cents", "to_cent_amount")),
]}


# edits that probe a partial rebuild (D14): the first is the scenario's, the other two
# change what other files resolve to, so rebuilding only the edited file is not enough
PROBE_EDITS = {
    "drop_cents": SCENARIOS["callers_after_edit"].edit,
    "rename_to_cents": ("shop/money.py", "def to_cents(amount):", "def to_cent_amount(amount):"),
    "unannotate_connect": ("shop/db.py", "def connect() -> Store:", "def connect():"),
}
