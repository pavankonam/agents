"""Scripted controls: fixed tool calls through the real loop, each with the outcome
and the exact rules it must end with (D8). They run without Ollama."""

from __future__ import annotations

from dataclasses import dataclass

from .agent import RunResult, run_scenario
from .llm import FakeClient, LLMResponse, ToolCall
from .scenario import SCENARIOS


def _turns(*turns) -> FakeClient:
    return FakeClient([LLMResponse(tool_calls=[ToolCall(n, a) for n, a in t]) for t in turns])


def _fin(*names, summary="done"):
    return [("finish", {"answer": list(names), "summary": summary})]


@dataclass(frozen=True)
class Control:
    scenario: str
    mode: str
    turns: tuple
    passed: bool
    rules: tuple = ()
    label: str = ""                # rubric label it must get, checked when declared (D21)
    note: str = ""
    policy: str | None = None      # stale graph policy for scenarios with an edit (D14)


TO_CENTS = sorted(SCENARIOS["callers_to_cents"].expected)
CONNECT = sorted(SCENARIOS["impact_connect"].expected)
ORDER = sorted(SCENARIOS["subclasses_order"].expected)
SUBTOTAL = sorted(SCENARIOS["callers_subtotal"].expected)
AFTER = sorted(SCENARIOS["callers_after_edit"].expected)
_path, _old, _new = SCENARIOS["callers_after_edit"].edit
EDIT = [("edit_file", {"path": _path, "old": _old, "new": _new})]

# the rename of day 4: two definitions-file edits, the import and call in models.py, the alias import (D18)
_R = [("shop/money.py", "def to_cents(amount):", "def to_cent_amount(amount):"),
      ("shop/money.py", "${to_cents(amount)", "${to_cent_amount(amount)"),
      ("shop/models.py", "from .money import to_cents", "from .money import to_cent_amount"),
      ("shop/models.py", "return to_cents(self.subtotal())", "return to_cent_amount(self.subtotal())"),
      ("shop/pricing.py", "from .money import to_cents as cents", "from .money import to_cent_amount as cents")]


def _edits(*idx):
    return [("edit_file", {"path": p, "old": o, "new": n}) for i, (p, o, n) in enumerate(_R) if i in idx]


CHANGED = ("shop.money.to_cent_amount", "shop.money.format_price", "shop.models.Order.total")

CONTROLS = {
    "graph_to_cents": Control("callers_to_cents", "graph", (
        [("callers", {"symbol": "shop.money.to_cents"})], _fin(*TO_CENTS)), True,
        note="one graph call follows the `cents` alias"),
    "files_to_cents": Control("callers_to_cents", "files", (
        [("grep", {"pattern": r"to_cents"})], [("read_file", {"path": "shop/money.py"})],
        [("read_file", {"path": "shop/models.py"})], [("read_file", {"path": "shop/pricing.py"})],
        _fin(*TO_CENTS)), True, note="grep, then every matching file read to see the enclosing function"),
    "files_grep_only": Control("callers_to_cents", "files", (
        [("grep", {"pattern": r"to_cents\("})],
        _fin("shop.money.format_price", "shop.models.Order.total")), False,
        note="answers from the matching lines and misses the call through the alias"),
    "graph_connect": Control("impact_connect", "graph", (
        [("callers", {"symbol": "connect", "depth": 3})], _fin(*CONNECT)), True),
    "files_connect": Control("impact_connect", "files", (
        [("grep", {"pattern": r"connect"})], [("read_file", {"path": "shop/orders.py"})],
        [("read_file", {"path": "shop/reports.py"})],
        [("grep", {"pattern": r"create_order|cancel_order|daily_report"})],
        [("read_file", {"path": "shop/api.py"})], [("read_file", {"path": "tests/test_orders.py"})],
        [("grep", {"pattern": r"handle_create|handle_cancel"})], _fin(*CONNECT)), True,
        note="three rounds of grep and read, one per level of callers"),
    "graph_connect_depth1": Control("impact_connect", "graph", (
        [("callers", {"symbol": "connect"})],
        _fin("shop.orders.create_order", "shop.orders.cancel_order", "shop.reports.daily_report")), False,
        note="depth 1 gives only direct callers; the handlers and the test are missing"),
    "graph_order": Control("subclasses_order", "graph", (
        [("subclasses", {"symbol": "shop.models.Order"})], _fin(*ORDER)), True),
    "files_order": Control("subclasses_order", "files", (
        [("grep", {"pattern": r"^class "})], _fin(*ORDER)), True,
        note="one grep shows every class line, so files are cheap here"),
    "files_order_narrow": Control("subclasses_order", "files", (
        [("grep", {"pattern": r"\(Order\)"})], _fin("shop.models.RushOrder")), False,
        note="a narrow search misses GiftOrder(RushOrder)"),
    "unknown_symbol": Control("callers_to_cents", "graph", (
        [("callers", {"symbol": "to_cent"})], [("callers", {"symbol": "shop.money.to_cents"})],
        _fin(*TO_CENTS)), True, ("G1",), note="a typo gets suggestions, not an empty list"),
    "ambiguous_symbol": Control("callers_to_cents", "graph", (
        [("callees", {"symbol": "total"})], [("callers", {"symbol": "to_cents"})],
        _fin(*TO_CENTS)), True, ("G2",), note="'total' names two methods; the host lists both"),
    "graph_tool_in_files_mode": Control("subclasses_order", "files", (
        [("subclasses", {"symbol": "Order"})], [("grep", {"pattern": r"^class "})], _fin(*ORDER)), True, ("T1",)),
    "unknown_answer": Control("subclasses_order", "graph", (
        [("subclasses", {"symbol": "Order"})], _fin("shop.models.RushOrder", "shop.gifts.GiftCard")), False,
        note="a name that is not in the repository is A1 and fails the answer"),
    "graph_subtotal": Control("callers_subtotal", "graph", (
        [("callers", {"symbol": "Order.subtotal"})], [("read_file", {"path": "shop/pricing.py"})],
        _fin(*SUBTOTAL)), True, note="the possible caller is read and confirmed before it is counted"),
    "files_subtotal": Control("callers_subtotal", "files", (
        [("grep", {"pattern": r"subtotal\("})], [("read_file", {"path": "shop/models.py"})],
        [("read_file", {"path": "shop/pricing.py"})], _fin(*SUBTOTAL)), True,
        note="grep finds both call lines, the reads name the enclosing functions"),
    "graph_subtotal_edges_only": Control("callers_subtotal", "graph", (
        [("callers", {"symbol": "Order.subtotal"})], _fin("shop.models.Order.total")), False,
        note="trusts the edges and drops the possible caller behind the untyped `order`"),
    "graph_edit_reindex": Control("callers_after_edit", "graph", (
        EDIT, [("callers", {"symbol": "shop.money.to_cents"})], _fin(*AFTER)), True,
        note="the query sees pricing.py changed and rebuilds it and orders.py, which imports it", policy="reindex"),
    "graph_edit_stale": Control("callers_after_edit", "graph", (
        EDIT, [("callers", {"symbol": "shop.money.to_cents"})], _fin(*AFTER, "shop.pricing.apply_discount")),
        False, note="the old graph still lists apply_discount and nothing says it is old", policy="stale"),
    "graph_edit_refuse": Control("callers_after_edit", "graph", (
        EDIT, [("callers", {"symbol": "shop.money.to_cents"})], [("grep", {"pattern": r"cents\("})],
        [("read_file", {"path": "shop/money.py"})], [("read_file", {"path": "shop/models.py"})],
        _fin(*AFTER)), True, ("S1",), note="S1 names pricing.py, the agent falls back to the files",
        policy="refuse"),
    "files_edit": Control("callers_after_edit", "files", (
        EDIT, [("grep", {"pattern": r"cents\("})], [("read_file", {"path": "shop/money.py"})],
        [("read_file", {"path": "shop/models.py"})], _fin(*AFTER)), True,
        note="files are never stale, the grep runs on the edited text"),
    "edit_invalid_then_fixed": Control("callers_after_edit", "graph", (
        [("edit_file", {"path": _path, "old": _old, "new": "return round(order.subtotal() * (1 - rate) * 100"})],
        EDIT, [("callers", {"symbol": "to_cents"})], _fin(*AFTER)), True, ("E3",),
        note="an edit that leaves the file unparsable is refused and the file is unchanged"),
    "edit_skipped": Control("callers_after_edit", "graph", (
        [("callers", {"symbol": "to_cents"})], _fin(*AFTER)), False,
        note="the right names without the edit: the verdict checks the file too"),
    "graph_rename": Control("rename_to_cents", "graph", (
        [("references", {"symbol": "shop.money.to_cents"})], _edits(0, 1, 2, 3, 4), _fin(*CHANGED)), True,
        note="references gives the definition, both imports and the three calls with their text"),
    "files_rename": Control("rename_to_cents", "files", (
        [("grep", {"pattern": r"\bto_cents\b"})], _edits(0, 1, 2, 3, 4), _fin(*CHANGED)), True,
        note="one grep shows all five lines, the alias import included"),
    "graph_rename_callers_only": Control("rename_to_cents", "graph", (
        [("callers", {"symbol": "shop.money.to_cents"})], _edits(0, 1, 3), _fin(*CHANGED)), False,
        note="callers are not a rename plan: both imports still name to_cents and the tests fail to import"),
    "files_rename_tests_pass": Control("rename_to_cents", "files", (
        [("grep", {"pattern": r"\bto_cents\b"})], _edits(0, 1, 2, 4), _fin(*CHANGED[:2])), False,
        note="misses the call in Order.total: the tests pass, no test calls it, the fresh index has a missing site"),
    "rename_ambiguous_edit": Control("rename_to_cents", "graph", (
        [("references", {"symbol": "to_cents"})],
        [("edit_file", {"path": "shop/models.py", "old": "to_cents", "new": "to_cent_amount"})],
        _edits(0, 1, 2, 3, 4), _fin(*CHANGED)), True, ("E2",),
        note="a bare name appears twice in models.py, E2, then one edit per line"),
    "files_order_wander": Control("subclasses_order", "files", (
        [("list_files", {})], [("read_file", {"path": "shop/db.py"})], [("read_file", {"path": "shop/api.py"})],
        [("grep", {"pattern": r"^class "})], _fin(*ORDER)), True,
        note="right, but two files read and never used: the rubric calls it WASTEFUL (D21)", label="WASTEFUL"),
    "no_answer": Control("callers_to_cents", "graph", (
        [("callers", {"symbol": "to_cents"})],), False, note="never calls finish"),
}


def run_control(name: str) -> RunResult:
    c = CONTROLS[name]
    return run_scenario(_turns(*c.turns), SCENARIOS[c.scenario], mode=c.mode, policy=c.policy)


def check_control(name: str, r: RunResult) -> list[str]:
    c = CONTROLS[name]
    diffs = []
    if r.passed != c.passed:
        diffs.append(f"passed {r.passed}, declared {c.passed}")
    if tuple(r.rules) != c.rules:
        diffs.append(f"rules {r.rules}, declared {list(c.rules)}")
    if c.label and r.rubric.get("label") != c.label:
        diffs.append(f"label {r.rubric.get('label')}, declared {c.label}")
    return diffs
