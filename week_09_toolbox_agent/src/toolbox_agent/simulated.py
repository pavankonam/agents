"""A simulated agent that reacts to the host, for sweeps over outages (D19) and catalog changes (D23).

It runs the bundle it was given in order, tries a failing tool twice, then searches
again. When the search refuses with H2 it tries the named tool `last_tries` more times
and then stops. The same agent runs with and without the health rules.

It fills in parameters by name from the schemas it is sent, follows `catalog_changed`
when the host gives it a rebuilt bundle, and searches again after L1, V1 or K3."""

from __future__ import annotations

import json

from .agent import RunResult, run_scenario
from .catalog import CATALOG
from .changes import Change
from .health import seeded_outages
from .llm import LLMResponse, ToolCall
from .scenario import SCENARIOS

QUERY = "refund a charge"
ARGS = {   # the world still refuses any id that no tool issued in the run
    "crm_find_customer": {"email": "maya@shop.example"},
    "billing_list_charges": {"customer_id": "cus_204"},
    "orders_search": {"customer_id": "cus_204"},
    "orders_get_payment": {"order_id": "ord_55"},
    "approvals_request": {"charge_id": "ch_872", "amount": 42.5, "reason": "charged twice"},
    "billing_create_refund": {"charge_id": "ch_872", "approval_id": "apr_1", "amount": 42.5},
    "billing_get_refund": {"refund_id": "ref_1"},
}

# what it writes into a parameter of a given name; the new ones come from catalog changes
VALUES = {k: v for a in ARGS.values() for k, v in a.items()} | {
    "ticket_id": "tic_18", "query": "charged twice", "channel": "email"}


class Follower:
    def __init__(self, max_searches: int = 3, last_tries: int = 1):
        self.max_searches, self.last_tries = max_searches, last_tries
        self.searches = 0
        self.todo: list[str] = []
        self.done: set[str] = set()
        self.last = ""
        self.tries = 0
        self.final_try = False

    def chat(self, messages: list[dict], tools: list[dict]) -> LLMResponse:
        name, args = self._next(json.loads(messages[-1]["content"]) if self.last else {})
        if name not in ("find_tools", "finish"):
            shape = next((t["function"]["parameters"] for t in tools if t["function"]["name"] == name), None)
            args = {p: VALUES[p] for p in shape["required"]} if shape else ARGS.get(name, {})
        self.last = name
        return LLMResponse(tool_calls=[ToolCall(name, dict(args))])

    def _next(self, out: dict) -> tuple[str, dict]:
        if not self.last:
            return self._search()
        note = out.get("catalog_changed", {})
        if note.get("bundles") and self.last != "find_tools":
            return self._replan(note["bundles"][0], "error" not in out)
        if self.last == "find_tools":
            bundle = out.get("bundle", {})
            if bundle.get("refused") == "H2":
                self.todo, self.final_try = bundle["down"][:1], True
            elif "refused" in bundle or "error" in out:
                return self._stop("the search refused the bundle")
            else:
                self.todo = [t for t in bundle["run_in_order"] if t not in self.done]
            self.tries = 0
        elif out.get("rule") == "O1":
            if self.final_try and self.tries >= self.last_tries:
                return self._stop(f"{self.last} is down and nothing else can do its part")
            if not self.final_try and self.tries >= 2:
                return self._search() if self.searches < self.max_searches else self._stop(f"{self.last} keeps failing")
        elif "error" in out:
            if out.get("rule") in ("L1", "V1", "K3") and self.searches < self.max_searches:
                return self._search()
            return self._stop(out["error"])
        else:
            self.done.add(self.last)
            self.todo.pop(0)
            self.tries = 0
            if self.final_try:            # it answered after all: ask for the whole bundle again
                self.final_try = False
                return self._search()
        if not self.todo:
            return "finish", {"summary": "Refunded ch_872 and checked that it settled."}
        self.tries += 1
        return self.todo[0], {}

    def _replan(self, bundle: dict, ok: bool) -> tuple[str, dict]:
        """The host built the bundle again: do what is left of it."""
        if ok:
            self.done.add(self.last)
        if "refused" in bundle:
            return self._stop(f"the catalog changed and {', '.join(bundle['missing'])} cannot be had any more")
        self.done |= set(bundle["already_ran"])
        self.todo = [t for t in bundle["run_in_order"] if t not in self.done]
        self.tries = 0
        if not self.todo:
            return "finish", {"summary": "Refunded ch_872 and checked that it settled."}
        self.tries = 1
        return self.todo[0], {}

    def _search(self) -> tuple[str, dict]:
        self.searches += 1
        return "find_tools", {"query": QUERY}

    def _stop(self, why: str) -> tuple[str, dict]:
        return "finish", {"summary": f"Not done: {why}."}


def follow(outages: dict, use_health: bool = True, last_tries: int = 1, **kw) -> RunResult:
    return run_scenario(Follower(last_tries=last_tries), SCENARIOS["duplicate_refund"], outages=outages, use_health=use_health,
                        max_steps=40, **kw)


def sweep(seeds: int, rate: float = 0.15, last_tries: int = 1) -> dict:
    """Same seeds with and without the health rules. Seeds that miss the refund chain say
    nothing about health, so they are counted apart."""
    rows = {True: [], False: []}
    hit = 0
    for seed in range(seeds):
        plan = {n: c for n, c in seeded_outages(CATALOG, seed, rate).items() if n in ARGS}
        if not plan:
            continue
        hit += 1
        for on in rows:
            rows[on].append(follow(plan, on, last_tries))
    both = list(zip(rows[True], rows[False]))
    return {"seeds": seeds, "hit": hit,
            "only_health": sum(a.passed and not b.passed for a, b in both),
            "only_plain": sum(b.passed and not a.passed for a, b in both),
            **{key: {"passed": sum(r.passed for r in rs),
                     "failed_calls": sum(r.rules.count("O1") for r in rs),
                     "steps": sum(r.steps for r in rs)}
               for key, rs in (("health", rows[True]), ("plain", rows[False]))}}


CHAIN = ("crm_find_customer", "billing_list_charges", "approvals_request", "billing_create_refund", "billing_get_refund")
GRID = {"rename": "{}_v2", "new id": "ticket_id:ticket_id", "new text": "channel:text", "remove": ""}


def drift_grid() -> list[tuple[str, Change]]:
    """Every kind of change to every tool of the refund chain, in force from each step of the run."""
    return [(kind, Change(step, {"new id": "param", "new text": "param"}.get(kind, kind), tool, value.format(tool)))
            for kind, value in GRID.items() for tool in CHAIN for step in range(2, 8)]


def drift() -> dict[str, dict[str, dict]]:
    """The whole grid under each way the host can handle a change. No randomness, so no seeds."""
    out: dict[str, dict[str, dict]] = {}
    for sync in ("rebuild", "refresh", "stale"):
        for kind, change in drift_grid():
            r = follow({}, changes=(change,), sync=sync)
            row = out.setdefault(sync, {}).setdefault(kind, dict.fromkeys(
                ("runs", "passed", "searches", "refused_calls", "steps", "unconfirmed", "schema_tokens"), 0))
            for k, v in (("runs", 1), ("passed", r.passed), ("searches", r.searches),
                         ("refused_calls", sum(x in ("L1", "V1", "V2", "K3") for x in r.rules)), ("steps", r.steps),
                         ("unconfirmed", r.verdict["goal_done"] and not r.verdict["confirmed"]), ("schema_tokens", r.schema_cost)):
                row[k] += v
    return out
