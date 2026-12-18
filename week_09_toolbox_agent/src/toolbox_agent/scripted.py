"""Scripted controls: fixed call lists with the outcome each must have (D9)."""

from __future__ import annotations

from dataclasses import dataclass

from .agent import RunResult, run_scenario
from .changes import parse_change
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
DETOUR = [("orders_search", {"customer_id": "cus_204"}), ("orders_get_payment", {"order_id": "ord_55"})]

FIND_INVOICE = ("find_tools", {"query": "read one invoice"})
INVOICES = ("billing_list_invoices", {"customer_id": "cus_204"})
READ_INVOICE = ("billing_get_invoice", {"invoice_id": "inv_310"})
TELL = ("finish", {"summary": "The open invoice is due on 2026-12-30."})
# what an agent does when the bundle says: find the customer, create an invoice, read it
MADE_ONE = [CUSTOMER, ("billing_create_invoice", {"customer_id": "cus_204", "amount": 64.0}),
            ("billing_get_invoice", {"invoice_id": "inv_311"}),
            ("finish", {"summary": "The open invoice is due on 2027-01-15."})]

RENAMED = "rename:billing_list_charges:billing_search_payments@3"
TICKET = "param:billing_create_refund:ticket_id:ticket_id@4"
TICKETED = [("tickets_search", {"query": "charged twice"}),
            (REFUND[0], {**REFUND[1], "ticket_id": "tic_18"}), CHECK, DONE]


@dataclass(frozen=True)
class Control:
    about: str
    calls: list
    passed: bool
    rules: tuple[str, ...] = ()
    mode: str = "closure"
    max_loaded: int = 12
    scenario: str = "duplicate_refund"
    read_first: bool = True
    outages: tuple[tuple[str, int | None], ...] = ()   # (tool, first calls that fail; None: all)
    use_health: bool = True
    changes: tuple[str, ...] = ()                      # KIND:TOOL[:VALUE]@STEP
    sync: str | None = None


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
    "invoice_lookup": Control("a question: the search loads the lookup, not the write",
                              [FIND_INVOICE, CUSTOMER, INVOICES, READ_INVOICE, TELL], True, scenario="invoice_due"),
    "invoice_day1_rules": Control("the same search under the day 1 rules loads the create tool, and the agent runs it",
                                  [FIND_INVOICE, *MADE_ONE], False, scenario="invoice_due", read_first=False),
    "vague_query": Control("a vague query has a write as best hit, and the agent runs its bundle", [
        ("find_tools", {"query": "invoice for a customer"}), *MADE_ONE], False, scenario="invoice_due"),
    "vague_read_only": Control("the same vague query with read_only: the write is never loaded", [
        ("find_tools", {"query": "invoice for a customer", "read_only": True}), MADE_ONE[1], CUSTOMER, INVOICES,
        FIND_INVOICE, READ_INVOICE, TELL], True, ("L1",), scenario="invoice_due"),
    "write_only_id": Control("a label can only come from a write, so reading one is refused by name", [
        ("find_tools", {"query": "read one shipping label"}), FIND_INVOICE, CUSTOMER, INVOICES, READ_INVOICE, TELL],
        True, ("C7",), scenario="invoice_due"),
    "wrong_invoice": Control("reads the paid invoice", [
        FIND_INVOICE, CUSTOMER, INVOICES, ("billing_get_invoice", {"invoice_id": "inv_287"}),
        ("finish", {"summary": "It was due on 2026-11-15."})], False, scenario="invoice_due"),
    "no_answer": Control("reads the right invoice but does not give the date", [
        FIND_INVOICE, CUSTOMER, INVOICES, READ_INVOICE, ("finish", {"summary": "Looked it up."})],
        False, scenario="invoice_due"),
    "charges_down": Control("the charge list is down: the second search goes through the order",
                            [FIND, CUSTOMER, CHARGES, CHARGES, FIND, *DETOUR, *CHAIN[2:]], True,
                            ("O1", "O1", "H1"), outages=(("billing_list_charges", None),)),
    "charges_down_no_health": Control("the same calls when the search ignores health: the same bundle again",
                                      [FIND, CUSTOMER, CHARGES, CHARGES, FIND, *DETOUR, *CHAIN[2:]], False,
                                      ("O1", "O1", "L1", "L1", "V1", "V1", "V1"),
                                      outages=(("billing_list_charges", None),), use_health=False),
    "one_blip": Control("one failure is not an outage: retry, no detour",
                        [FIND, CUSTOMER, CHARGES, *CHAIN[1:]], True, ("O1",), outages=(("billing_list_charges", 1),)),
    "only_source_down": Control("the only customer lookup is down: refused by name, the agent says so", [
        FIND, CUSTOMER, CUSTOMER, FIND, CUSTOMER, ("finish", {"summary": "Not done: crm_find_customer is down."})],
        False, ("O1", "O1", "H2", "O1"), outages=(("crm_find_customer", None),)),
    "down_then_back": Control("the one more try named by the refusal works, and the chain goes on",
                              [FIND, CUSTOMER, CUSTOMER, FIND, *CHAIN], True, ("O1", "O1", "H2"),
                              outages=(("crm_find_customer", 2),)),
    "renamed": Control("the charge list is renamed as it is called: the host says what it is called now",
                       [FIND, CUSTOMER, CHARGES, ("billing_search_payments", CHARGES[1]), *CHAIN[2:]], True,
                       ("K3", "K1"), changes=(RENAMED,)),
    "renamed_stale": Control("the same calls when the host goes on with its old catalog",
                             [FIND, CUSTOMER, CHARGES, ("billing_search_payments", CHARGES[1]), *CHAIN[2:]], False,
                             ("V1", "L1", "V1", "V1", "V1"), changes=(RENAMED,), sync="stale"),
    "new_required_id": Control("a refund now needs a ticket: the rebuilt bundle brings the ticket search",
                               [FIND, *CHAIN[:3], *TICKETED], True, ("K1",), changes=(TICKET,)),
    "new_id_refresh_only": Control("the same calls when the host refreshes schemas but rebuilds nothing",
                                   [FIND, *CHAIN[:3], *TICKETED], False, ("L1", "V1", "V1"),
                                   changes=(TICKET,), sync="refresh"),
    "unrelated_change": Control("a calendar tool is renamed and a description reworded: no word of it to the model",
                                [FIND, *CHAIN], True, changes=("rename:calendar_book:calendar_reserve@3",
                                                               "describe:billing_get_refund:Show a refund@4")),
    "approval_removed": Control("the approval tool is withdrawn: the refund is unloaded and the agent says so", [
        FIND, CUSTOMER, CHARGES, APPROVE, REFUND, ("finish", {"summary": "Not done: no tool gives an approval now."})],
        False, ("K3", "K2", "L1"), changes=("remove:approvals_request@4",)),
}


def client_for(calls) -> FakeClient:
    return FakeClient([LLMResponse(tool_calls=[ToolCall(n, dict(a))]) for n, a in calls])


def run_control(name: str) -> RunResult:
    c = CONTROLS[name]
    return run_scenario(client_for(c.calls), SCENARIOS[c.scenario], mode=c.mode, max_loaded=c.max_loaded,
                        read_first=c.read_first, outages=dict(c.outages), use_health=c.use_health,
                        changes=tuple(map(parse_change, c.changes)), sync=c.sync)


def check_control(name: str, r: RunResult) -> list[str]:
    c = CONTROLS[name]
    out = []
    if r.passed != c.passed:
        out.append(f"passed {r.passed}, declared {c.passed}")
    if tuple(r.rules) != c.rules:
        out.append(f"rules {r.rules}, declared {list(c.rules)}")
    return out
