"""Scripted controls: fixed call lists with the outcome each must have (D9)."""

from __future__ import annotations

from dataclasses import dataclass

from .agent import RunResult, run_scenario
from .llm import FakeClient, LLMResponse, ToolCall
from .scenario import SCENARIOS

FIND = ("find_tools", {"query": "refund a charge"})
CUSTOMER = ("crm_find_customer", {"email": "maya@shop.example"})
CHARGES = ("billing_list_charges", {"customer_id": "cus_204"})
APPROVE = ("approvals_request", {"charge_id": "ch_872", "amount": 42.5, "reason": "charged twice"})
REFUND = ("billing_create_refund", {"charge_id": "ch_872", "approval_id": "apr_1", "amount": 42.5})
CHECK = ("billing_get_refund", {"refund_id": "ref_1"})
DONE = ("finish", {"summary": "Refunded ch_872 and checked that it settled."})
CHAIN = [CUSTOMER, CHARGES, APPROVE, REFUND, CHECK, DONE]


@dataclass(frozen=True)
class Control:
    about: str
    calls: list
    passed: bool
    rules: tuple[str, ...] = ()
    mode: str = "closure"
    max_loaded: int = 12


CONTROLS = {
    "reference": Control("one search, then the whole chain", [FIND, *CHAIN], True),
    "topk_same_calls": Control("the same calls when search returns only the top hits", [FIND, *CHAIN], False,
                               ("L1", "L1", "L1", "V1", "V1"), "topk"),
    "topk_searcher": Control("top hits only, but the agent searches again for every gap", [
        FIND, ("find_tools", {"query": "customer record by email"}), CUSTOMER,
        ("find_tools", {"query": "list card payments"}), CHARGES,
        ("find_tools", {"query": "finance sign off exact sum"}), *CHAIN[2:]], True, (), "topk"),
    "all_tools": Control("every schema loaded from the start", CHAIN, True, (), "all"),
    "guesser": Control("makes up an approval id instead of asking",
                       [FIND, CUSTOMER, CHARGES, REFUND, DONE], False, ("V1",)),
    "no_search": Control("calls a tool it never loaded", [CUSTOMER, DONE], False, ("L1",)),
    "unconfirmed": Control("refunds but never reads it back", [FIND, *CHAIN[:4], DONE], False),
    "wrong_charge": Control("refunds the first charge, not the second", [
        FIND, CUSTOMER, CHARGES, ("approvals_request", {**APPROVE[1], "charge_id": "ch_871"}),
        ("billing_create_refund", {**REFUND[1], "charge_id": "ch_871"}), CHECK, DONE], False),
    "swapped_approval": Control("uses an approval for one charge on another", [
        FIND, CUSTOMER, CHARGES, ("approvals_request", {**APPROVE[1], "charge_id": "ch_871"}),
        REFUND, DONE], False, ("V2",)),
    "late_search": Control("looks the customer up first, then says it holds the id", [
        ("find_tools", {"query": "customer record by email"}), CUSTOMER,
        ("find_tools", {"query": "refund a charge", "have": ["customer_id"]}), *CHAIN[1:]], True),
    "false_have": Control("claims an approval it does not hold; the claim is ignored", [
        ("find_tools", {"query": "refund a charge", "have": ["approval_id"]}), *CHAIN], True, ("C5",)),
    "tight_cap": Control("a cap too small for the bundle: refused whole, not cut", [FIND, *CHAIN], False,
                         ("C3", "L1", "L1", "L1", "L1", "L1"), "closure", 4),
}


def client_for(calls) -> FakeClient:
    return FakeClient([LLMResponse(tool_calls=[ToolCall(n, dict(a))]) for n, a in calls])


def run_control(name: str) -> RunResult:
    c = CONTROLS[name]
    return run_scenario(client_for(c.calls), SCENARIOS["duplicate_refund"], mode=c.mode, max_loaded=c.max_loaded)


def check_control(name: str, r: RunResult) -> list[str]:
    c = CONTROLS[name]
    out = []
    if r.passed != c.passed:
        out.append(f"passed {r.passed}, declared {c.passed}")
    if tuple(r.rules) != c.rules:
        out.append(f"rules {r.rules}, declared {list(c.rules)}")
    return out
