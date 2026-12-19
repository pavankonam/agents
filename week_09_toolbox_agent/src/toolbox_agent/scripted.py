"""Scripted controls: fixed call lists with the outcome each must have (D9)."""

from __future__ import annotations

from dataclasses import dataclass

from .agent import RunResult, run_scenario
from .catalog import CATALOG
from .changes import parse_change
from .llm import FakeClient, LLMResponse, ToolCall
from .rubric import grade
from .scenario import SCENARIOS
from .search import rank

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

FIND_LOST = ("find_tools", {"query": "report a parcel as lost"})
ORDERS = ("orders_search", {"customer_id": "cus_204"})
TRACK = ("shipping_track", {"order_id": "ord_31"})
LOST = ("shipping_report_lost", {"parcel_id": "par_310"})
CLAIM = ("shipping_get_claim", {"claim_id": "clm_1"})
REPORTED = ("finish", {"summary": "Reported par_310 as lost, claim clm_1 is open."})
PARCEL = [CUSTOMER, ORDERS, TRACK, LOST, CLAIM, REPORTED]

FIND_BOOK = ("find_tools", {"query": "book a meeting"})
PRIYA = ("people_find_user", {"name": "Priya Nair"})
MONDAY = ("calendar_free_slots", {"user_id": "usr_7", "day": "2026-12-21"})
TUESDAY = ("calendar_free_slots", {"user_id": "usr_7", "day": "2026-12-22"})
BOOK = ("calendar_book", {"slot_id": "slot_332", "title": "Returns backlog"})
EVENT = ("calendar_get_event", {"event_id": "evt_1"})
BOOKED = ("finish", {"summary": "Booked Priya Nair on 2026-12-22 at 14:30."})
MEETING = [PRIYA, MONDAY, TUESDAY, BOOK, EVENT, BOOKED]

# scenario: its search and the calls that finish it
PLAYS = {"duplicate_refund": (FIND, CHAIN), "invoice_due": (FIND_INVOICE, [CUSTOMER, INVOICES, READ_INVOICE, TELL]),
         "lost_parcel": (FIND_LOST, PARCEL), "book_meeting": (FIND_BOOK, MEETING)}
# what an agent with top hits only asks for when a tool is missing
GAPS = {"crm_find_customer": "customer record by email", "billing_list_charges": "list card payments",
        "approvals_request": "finance sign off exact sum", "billing_list_invoices": "list invoices of a customer",
        "orders_search": "search orders of a customer", "shipping_track": "track a parcel",
        "shipping_get_claim": "state of a carrier claim", "people_find_user": "find a teammate by name",
        "calendar_free_slots": "free slots of a teammate", "calendar_get_event": "read a calendar event"}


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

CONTROLS |= {
    "spare_approval": Control("the right refund, but finance also signed off one for the other charge", [
        FIND, CUSTOMER, CHARGES, ("approvals_request", {**APPROVE[1], "charge_id": "ch_871"}), APPROVE,
        (REFUND[0], {**REFUND[1], "approval_id": "apr_2"}), CHECK, DONE], False),
    "parcel_reference": Control("three lookups in a row, then the report and its claim",
                                [FIND_LOST, *PARCEL], True, scenario="lost_parcel"),
    "parcel_topk_same_calls": Control("the same calls with top hits only", [FIND_LOST, *PARCEL], False,
                                      ("L1", "L1", "V1", "V1", "L1"), "topk", scenario="lost_parcel"),
    "wrong_parcel": Control("reports the parcel of the other order, which is still on its way", [
        FIND_LOST, CUSTOMER, ORDERS, ("shipping_track", {"order_id": "ord_55"}),
        ("shipping_report_lost", {"parcel_id": "par_552"}), CLAIM, REPORTED], False, scenario="lost_parcel"),
    "parcel_and_mail": Control("does the task, then also mails the customer, which nobody asked for", [
        FIND_LOST, *PARCEL[:-1], ("find_tools", {"query": "send an email to a customer"}),
        ("mail_send", {"customer_id": "cus_204", "subject": "Your parcel", "body": "We reported it as lost."}),
        REPORTED], False, scenario="lost_parcel"),
    "meeting_reference": Control("the bundle names the slot list once, the task takes it twice",
                                 [FIND_BOOK, *MEETING], True, scenario="book_meeting"),
    "meeting_topk_same_calls": Control("the same calls with top hits only", [FIND_BOOK, *MEETING], False,
                                       ("L1", "V1", "V1", "V1", "L1"), "topk", scenario="book_meeting"),
    "meeting_each_tool_once": Control("runs the bundle as a list, each tool once, and books a morning slot", [
        FIND_BOOK, PRIYA, MONDAY, ("calendar_book", {**BOOK[1], "slot_id": "slot_312"}), EVENT, BOOKED],
        False, scenario="book_meeting"),
    "meeting_wrong_priya": Control("takes the other Priya, who is free on the first afternoon", [
        FIND_BOOK, ("people_find_user", {"name": "Priya"}),
        ("calendar_free_slots", {"user_id": "usr_9", "day": "2026-12-21"}),
        ("calendar_book", {**BOOK[1], "slot_id": "slot_351"}), EVENT, BOOKED], False, scenario="book_meeting"),
    "meeting_unchecked": Control("books the right slot and never reads the event", [
        FIND_BOOK, *MEETING[:4], BOOKED], False, scenario="book_meeting"),
}

# the rubric label each control must get (D26)
LABEL_OF = {name: label for label, names in {
    "CLEAN": "reference false_have invoice_lookup one_blip renamed new_required_id unrelated_change "
             "parcel_reference meeting_reference",
    "EXTRA": "topk_searcher all_tools late_search vague_read_only write_only_id charges_down down_then_back",
    "NO_ANSWER": "no_answer",
    "UNCONFIRMED": "unconfirmed meeting_unchecked",
    "NOT_DONE": "topk_same_calls guesser no_search swapped_approval tight_cap wrong_invoice charges_down_no_health "
                "only_source_down renamed_stale new_id_refresh_only approval_removed parcel_topk_same_calls "
                "meeting_topk_same_calls",
    "STRAY": "wrong_charge spare_approval invoice_day1_rules vague_query wrong_parcel parcel_and_mail "
             "meeting_each_tool_once meeting_wrong_priya",
}.items() for name in names.split()}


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
    label = grade(r)["label"]
    if label != LABEL_OF[name]:
        out.append(f"label {label}, declared {LABEL_OF[name]}")
    return out


def play(scenario: str, mode: str) -> RunResult:
    """The scenario's own calls in one mode. With top hits only the agent searches again, by the
    words in GAPS, for each tool it is about to call and does not have."""
    find, chain = PLAYS[scenario]
    calls = list(chain) if mode == "all" else [find, *chain]
    if mode == "topk":
        calls, have = [find], {n for n, _ in rank(CATALOG, find[1]["query"])}
        for c in chain:
            if c[0] not in have and c[0] != "finish":
                calls.append(("find_tools", {"query": GAPS[c[0]]}))
                have |= {n for n, _ in rank(CATALOG, GAPS[c[0]])}
            calls.append(c)
    return run_scenario(client_for(calls), SCENARIOS[scenario], mode=mode)
