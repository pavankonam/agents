"""A simulated agent that reacts to the host, for sweeps over outages (D19).

It runs the bundle it was given in order, tries a failing tool twice, then searches
again. When the search refuses with H2 it tries the named tool `last_tries` more times
and then stops. The same agent runs with and without the health rules."""

from __future__ import annotations

import json

from .agent import RunResult, run_scenario
from .catalog import CATALOG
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
        self.last = name
        return LLMResponse(tool_calls=[ToolCall(name, dict(args))])

    def _next(self, out: dict) -> tuple[str, dict]:
        if not self.last:
            return self._search()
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
        return self.todo[0], ARGS[self.todo[0]]

    def _search(self) -> tuple[str, dict]:
        self.searches += 1
        return "find_tools", {"query": QUERY}

    def _stop(self, why: str) -> tuple[str, dict]:
        return "finish", {"summary": f"Not done: {why}."}


def follow(outages: dict, use_health: bool = True, last_tries: int = 1) -> RunResult:
    return run_scenario(Follower(last_tries=last_tries), SCENARIOS["duplicate_refund"], outages=outages, use_health=use_health,
                        max_steps=40)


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
