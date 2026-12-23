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
    note: str = ""


TO_CENTS = sorted(SCENARIOS["callers_to_cents"].expected)
CONNECT = sorted(SCENARIOS["impact_connect"].expected)
ORDER = sorted(SCENARIOS["subclasses_order"].expected)
SUBTOTAL = sorted(SCENARIOS["callers_subtotal"].expected)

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
    "no_answer": Control("callers_to_cents", "graph", (
        [("callers", {"symbol": "to_cents"})],), False, note="never calls finish"),
}


def run_control(name: str) -> RunResult:
    c = CONTROLS[name]
    return run_scenario(_turns(*c.turns), SCENARIOS[c.scenario], mode=c.mode)


def check_control(name: str, r: RunResult) -> list[str]:
    c = CONTROLS[name]
    diffs = []
    if r.passed != c.passed:
        diffs.append(f"passed {r.passed}, declared {c.passed}")
    if tuple(r.rules) != c.rules:
        diffs.append(f"rules {r.rules}, declared {list(c.rules)}")
    return diffs
