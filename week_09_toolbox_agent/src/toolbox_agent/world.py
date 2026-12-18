"""Simulated services. Ids only work if a tool issued them in this run, and the
verdict is read from `effects`, never from what the model says (D7)."""

from __future__ import annotations

from collections import Counter

from .catalog import PLAIN, Tool
from .changes import Change, apply_change
from .health import Outages


class World:
    def __init__(self, catalog: dict[str, Tool], outages: Outages | None = None,
                 changes: tuple[Change, ...] = ()):
        self.catalog = self.first = catalog    # `first` is what the verdict goes by
        self.version = 1
        self.pending = sorted(changes, key=lambda c: c.step)
        self.service: dict[str, str] = {}      # new tool name: the name its service had at the start
        self.outages = outages or {}
        self.asked: Counter[str] = Counter()   # calls that reached each service
        self.issued: dict[str, set[str]] = {}
        self.effects: list[dict] = []
        self.customers = {"maya@shop.example": "cus_204"}
        self.charges = {
            "ch_871": {"customer": "cus_204", "order": "ord_55", "amount": 42.5, "date": "2026-12-09 10:02"},
            "ch_872": {"customer": "cus_204", "order": "ord_55", "amount": 42.5, "date": "2026-12-09 10:03"},
            "ch_640": {"customer": "cus_204", "order": "ord_31", "amount": 18.0, "date": "2026-11-20 16:40"},
        }
        self.tickets = {"tic_18": "charged twice for order ord_55", "tic_07": "parcel is late"}
        self.approvals: dict[str, dict] = {}
        self.refunds: dict[str, dict] = {}
        self.invoices = {
            "inv_287": {"customer": "cus_204", "amount": 31.0, "state": "paid", "due": "2026-11-15"},
            "inv_310": {"customer": "cus_204", "amount": 64.0, "state": "open", "due": "2026-12-30"},
        }

    def issue(self, type_: str, value: str) -> str:
        self.issued.setdefault(type_, set()).add(value)
        return value

    def advance(self, step: int) -> None:
        """Put every change due by this step into force. Whoever holds the old catalog keeps it."""
        while self.pending and self.pending[0].step <= step:
            c = self.pending.pop(0)
            self.catalog = apply_change(self.catalog, c)
            self.version += 1
            if c.kind == "rename":
                self.service[c.value] = self.service.pop(c.tool, c.tool)

    def call(self, name: str, args: dict, step: int) -> dict:
        tool = self.catalog.get(name)
        service = self.service.get(name, name)
        if tool is None:      # only a host with an old catalog gets here
            out = {"error": f"no such tool {name}", "rule": "V1"}
        else:
            out = self._check(tool, args) or self._outage(service) or getattr(self, f"_{service}", self._other)(args)
        self.effects.append({"step": step, "tool": name, "service": service, "args": args,
                             "write": bool(tool and tool.write),
                             "ok": "error" not in out, "rule": out.get("rule", "-"), "result": out})
        return out

    def _check(self, tool: Tool, args: dict) -> dict | None:
        """V1: every parameter present, numbers are numbers, ids were issued here."""
        for p, t in tool.params:
            if args.get(p) in (None, ""):
                return {"error": f"missing parameter {p}", "rule": "V1"}
            if t in ("amount", "number"):
                if isinstance(args[p], bool) or not isinstance(args[p], (int, float)):
                    return {"error": f"{p} must be a number", "rule": "V1"}
            elif not isinstance(args[p], str):
                return {"error": f"{p} must be a string", "rule": "V1"}
            elif t not in PLAIN and args[p] not in self.issued.get(t, ()):
                return {"error": f"unknown {t} {args[p]!r}: ids come from tool results", "rule": "V1"}
        return None

    def _outage(self, name: str) -> dict | None:
        """O1: the service does not answer. The call has no effect, a write is not half done."""
        self.asked[name] += 1
        if name in self.outages:
            fails = self.outages[name]
            if fails is None or self.asked[name] <= fails:
                return {"error": f"{name}: service unavailable", "rule": "O1"}
        return None

    def _other(self, args: dict) -> dict:
        return {"ok": True, "records": []}

    def _crm_find_customer(self, a):
        cid = self.customers.get(a["email"])
        return {"customer_id": self.issue("customer_id", cid)} if cid else {"error": "no such customer", "rule": "V2"}

    def _billing_list_charges(self, a):
        rows = [{"charge_id": self.issue("charge_id", c), **{k: v for k, v in d.items() if k != "customer"}}
                for c, d in self.charges.items() if d["customer"] == a["customer_id"]]
        return {"charges": rows}

    def _orders_search(self, a):
        mine = sorted({d["order"] for d in self.charges.values() if d["customer"] == a["customer_id"]})
        return {"orders": [{"order_id": self.issue("order_id", o)} for o in mine]}

    def _orders_get_payment(self, a):
        rows = [{"charge_id": self.issue("charge_id", c), "amount": d["amount"], "date": d["date"]}
                for c, d in self.charges.items() if d["order"] == a["order_id"]]
        return {"order_id": a["order_id"], "charges": rows}

    def _tickets_search(self, a):
        asked = set(a["query"].lower().split())
        return {"tickets": [{"ticket_id": self.issue("ticket_id", t), "subject": s}
                            for t, s in self.tickets.items() if asked & set(s.split())]}

    def _approvals_request(self, a):
        if a["amount"] != self.charges[a["charge_id"]]["amount"]:
            return {"error": "the sum differs from the charge", "rule": "V2"}
        aid = self.issue("approval_id", f"apr_{len(self.approvals) + 1}")
        self.approvals[aid] = {"charge_id": a["charge_id"], "amount": a["amount"], "by": "finance"}
        return {"approval_id": aid, **self.approvals[aid]}

    def _approvals_get(self, a):
        return {"approval_id": a["approval_id"], **self.approvals[a["approval_id"]]}

    def _billing_create_refund(self, a):
        ap = self.approvals[a["approval_id"]]
        if (ap["charge_id"], ap["amount"]) != (a["charge_id"], a["amount"]):
            return {"error": "the approval is for another charge or sum", "rule": "V2"}
        if any(r["charge_id"] == a["charge_id"] for r in self.refunds.values()):
            return {"error": "this charge is already refunded", "rule": "V2"}
        rid = self.issue("refund_id", f"ref_{len(self.refunds) + 1}")
        self.refunds[rid] = {"charge_id": a["charge_id"], "amount": a["amount"]}
        return {"refund_id": rid, "status": "submitted"}

    def _billing_get_refund(self, a):
        return {"refund_id": a["refund_id"], "status": "settled", **self.refunds[a["refund_id"]]}

    def _billing_list_refunds(self, a):
        mine = [r for r, d in self.refunds.items() if self.charges[d["charge_id"]]["customer"] == a["customer_id"]]
        return {"refunds": [{"refund_id": self.issue("refund_id", r), **self.refunds[r]} for r in mine]}

    def _billing_list_invoices(self, a):
        # no due date here, so the invoice itself has to be read
        rows = [{"invoice_id": self.issue("invoice_id", i), "amount": d["amount"], "state": d["state"]}
                for i, d in self.invoices.items() if d["customer"] == a["customer_id"]]
        return {"invoices": rows}

    def _billing_create_invoice(self, a):
        iid = self.issue("invoice_id", f"inv_{309 + len(self.invoices)}")
        self.invoices[iid] = {"customer": a["customer_id"], "amount": a["amount"], "state": "open",
                              "due": "2027-01-15"}
        return {"invoice_id": iid, "state": "open"}

    def _billing_get_invoice(self, a):
        d = self.invoices[a["invoice_id"]]
        return {"invoice_id": a["invoice_id"], **{k: v for k, v in d.items() if k != "customer"}}

    def _billing_void_invoice(self, a):
        d = self.invoices[a["invoice_id"]]
        if d["state"] != "open":
            return {"error": f"the invoice is {d['state']}, only an open one can be voided", "rule": "V2"}
        d["state"] = "void"
        return {"invoice_id": a["invoice_id"], "state": "void"}
