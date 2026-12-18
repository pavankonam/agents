"""The tool catalog. A tool declares the types of its parameters and of what it
produces, so "what has to run first" is derived and not written by hand (D3)."""

from __future__ import annotations

import json
from dataclasses import dataclass

# Types a person can write in a task. Every other type is an id some tool issues.
PLAIN = frozenset({"text", "email", "amount", "date", "number"})


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    params: tuple[tuple[str, str], ...] = ()   # (parameter name, type)
    produces: tuple[str, ...] = ()
    write: bool = False
    confirm: str | None = None                 # the read that proves a write landed

    @property
    def needs(self) -> tuple[str, ...]:
        """Id types this tool cannot run without."""
        return tuple(dict.fromkeys(t for _, t in self.params if t not in PLAIN))

    def schema(self) -> dict:
        props = {n: {"type": "number" if t in ("amount", "number") else "string", "description": t}
                 for n, t in self.params}
        return {"type": "function", "function": {
            "name": self.name, "description": self.description,
            "parameters": {"type": "object", "properties": props, "required": [n for n, _ in self.params]}}}


def schema_tokens(schemas: list[dict]) -> int:
    """Host side estimate, four characters per token (D8)."""
    return sum(len(json.dumps(s)) for s in schemas) // 4


def _t(name, description, params="", produces="", write=False, confirm=None) -> Tool:
    pairs = tuple(tuple(p.split(":")) for p in params.split())
    return Tool(name, description, pairs, tuple(produces.split()), write, confirm)


CATALOG: dict[str, Tool] = {t.name: t for t in [
    # customers
    _t("crm_find_customer", "Look up a customer record by email address", "email:email", "customer_id"),
    _t("crm_get_profile", "Read name, plan and language of a customer", "customer_id:customer_id"),
    _t("crm_add_note", "Add an internal note to a customer record", "customer_id:customer_id text:text",
       "note_id", True, "crm_list_notes"),
    _t("crm_list_notes", "List internal notes on a customer record", "customer_id:customer_id"),
    _t("crm_set_plan", "Change the subscription plan of a customer", "customer_id:customer_id plan:text",
       "", True, "crm_get_profile"),
    _t("crm_merge_records", "Merge two duplicate customer records into one",
       "customer_id:customer_id duplicate_id:customer_id", "", True, "crm_get_profile"),
    # billing
    _t("billing_list_charges", "List card payments taken from a customer, with date and order",
       "customer_id:customer_id", "charge_id"),
    _t("billing_create_refund", "Refund a charge back to the card it came from",
       "charge_id:charge_id approval_id:approval_id amount:amount", "refund_id", True, "billing_get_refund"),
    _t("billing_get_refund", "Read the status of one refund", "refund_id:refund_id"),
    _t("billing_list_refunds", "List refunds a customer has received", "customer_id:customer_id", "refund_id"),
    _t("billing_refund_report", "Monthly report of refund totals by reason", "month:date"),
    _t("billing_refund_policy", "Read the written refund policy for a product line", "product_line:text"),
    _t("billing_create_invoice", "Create an invoice for a customer", "customer_id:customer_id amount:amount",
       "invoice_id", True, "billing_get_invoice"),
    _t("billing_get_invoice", "Read one invoice", "invoice_id:invoice_id"),
    _t("billing_list_invoices", "List invoices sent to a customer, paid or open", "customer_id:customer_id",
       "invoice_id"),
    _t("billing_void_invoice", "Void an unpaid invoice", "invoice_id:invoice_id", "", True, "billing_get_invoice"),
    _t("billing_apply_credit", "Give store credit to a customer", "customer_id:customer_id amount:amount",
       "credit_id", True, "billing_list_credits"),
    _t("billing_list_credits", "List store credit held by a customer", "customer_id:customer_id"),
    # approvals
    _t("approvals_request", "Ask finance to sign off an exact sum for one payment",
       "charge_id:charge_id amount:amount reason:text", "approval_id", True, "approvals_get"),
    _t("approvals_get", "Read who signed off an approval and for what sum", "approval_id:approval_id"),
    _t("approvals_list_pending", "List approvals that still wait for finance"),
    # orders and shipping
    _t("orders_search", "Search orders of a customer", "customer_id:customer_id", "order_id"),
    _t("orders_get", "Read the lines and state of one order", "order_id:order_id"),
    # the second way to a charge_id, so health has something to choose from (D16)
    _t("orders_get_payment", "Show how an order was paid", "order_id:order_id", "charge_id"),
    _t("orders_cancel", "Cancel an order that has not shipped", "order_id:order_id", "", True, "orders_get"),
    _t("orders_change_address", "Change the delivery address of an order", "order_id:order_id address:text",
       "", True, "orders_get"),
    _t("shipping_track", "Track the parcel of an order", "order_id:order_id", "parcel_id"),
    _t("shipping_create_label", "Create a return shipping label for an order", "order_id:order_id",
       "label_id", True, "shipping_get_label"),
    _t("shipping_get_label", "Read one shipping label", "label_id:label_id"),
    _t("shipping_report_lost", "Report a parcel as lost to the carrier", "parcel_id:parcel_id",
       "claim_id", True, "shipping_get_claim"),
    _t("shipping_get_claim", "Read the state of a carrier claim", "claim_id:claim_id"),
    # stock
    _t("stock_find_item", "Find a product in the warehouse by name", "name:text", "item_id"),
    _t("stock_get_level", "Read how many units of a product are left", "item_id:item_id"),
    _t("stock_adjust", "Correct the stock count of a product", "item_id:item_id delta:number",
       "", True, "stock_get_level"),
    _t("stock_reserve", "Reserve units of a product for an order", "item_id:item_id order_id:order_id units:number",
       "reservation_id", True, "stock_get_reservation"),
    _t("stock_get_reservation", "Read one stock reservation", "reservation_id:reservation_id"),
    # support and messages
    _t("tickets_search", "Search support tickets by words", "query:text", "ticket_id"),
    _t("tickets_get", "Read one support ticket", "ticket_id:ticket_id"),
    _t("tickets_close", "Close a support ticket", "ticket_id:ticket_id", "", True, "tickets_get"),
    _t("tickets_assign", "Assign a support ticket to a teammate", "ticket_id:ticket_id user_id:user_id",
       "", True, "tickets_get"),
    _t("mail_send", "Send an email to a customer", "customer_id:customer_id subject:text body:text",
       "message_id", True, "mail_get_status"),
    _t("mail_get_status", "Read the delivery status of an email", "message_id:message_id"),
    _t("mail_list_sent", "List emails already sent to a customer", "customer_id:customer_id", "message_id"),
    # people and calendar
    _t("people_find_user", "Find a teammate by name", "name:text", "user_id"),
    _t("calendar_free_slots", "List free meeting slots of a teammate", "user_id:user_id day:date", "slot_id"),
    _t("calendar_book", "Book a meeting in a free slot", "slot_id:slot_id title:text", "event_id", True,
       "calendar_get_event"),
    _t("calendar_get_event", "Read one calendar event", "event_id:event_id"),
    _t("calendar_list_events", "List calendar events of a teammate on a day", "user_id:user_id day:date", "event_id"),
    # documents; nothing here issues a vault_id, on purpose (C4)
    _t("docs_search", "Search internal documents by words", "query:text", "doc_id"),
    _t("docs_read", "Read one internal document", "doc_id:doc_id"),
    _t("docs_archive", "Archive a document into a records vault", "doc_id:doc_id vault_id:vault_id",
       "", True, "docs_read"),
]}


def check_catalog(catalog: dict[str, Tool]) -> list[str]:
    """Problems a catalog author should fix: names only, the search still runs."""
    made = {t for tool in catalog.values() for t in tool.produces}
    out = []
    for tool in catalog.values():
        out += [f"{tool.name}: nothing produces {t}" for t in tool.needs if t not in made]
        if tool.write and not tool.confirm:
            out.append(f"{tool.name}: write without a confirm tool")
        if tool.confirm and tool.confirm not in catalog:
            out.append(f"{tool.name}: confirm tool {tool.confirm} does not exist")
        elif tool.confirm and catalog[tool.confirm].write:
            out.append(f"{tool.name}: confirm tool {tool.confirm} is a write")
    looked_up = {t for tool in catalog.values() if not tool.write for t in tool.produces}
    out += [f"{tool.name}: only a write issues {t} (C7)" for tool in catalog.values() if not tool.write
            for t in tool.needs if t in made - looked_up]
    return out
