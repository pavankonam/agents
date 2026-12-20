"""Seeded eval over variants (D29 to D32). A seed fixes the scenario, the order in which the
wordings are tried, the size of the catalog and the cap on loaded tools. The same simulated
agent then runs the variant with closure search, with top hits only (3 or 1 per search) and with
every tool loaded.

The agent knows which tools its task takes and recognises them when it sees them, so the eval
measures what the search gives it and not how well a model judges a tool."""

from __future__ import annotations

import json
import random
from dataclasses import dataclass

from .agent import RunResult, run_scenario
from .catalog import CATALOG, Tool
from .llm import LLMClient, LLMResponse, ToolCall
from .rubric import grade
from .scenario import SCENARIOS
from .scripted import PLAYS

# name: search mode and how many hits a search looks at. Top 1 was added when the first numbers
# showed that top 3 mostly loses to its own spare hits (D31)
STACKS = {"closure": ("closure", 3), "top 3": ("topk", 3), "top 1": ("topk", 1), "all": ("all", 3)}
SIZES = (51, 101, 201)
CAPS = (6, 8, 12)

# Other departments, five tools each. Some share words with the tasks on purpose; none shares an
# id type with the shop, so a wrong hit can never do part of the job.
OTHERS = [tuple(x.split(":")) for x in """
hr:leave request|hr:contract|hr:payslip|hr:training course|travel:trip|travel:hotel booking|travel:travel refund
expenses:expense claim|expenses:company card charge|procurement:purchase order|procurement:supplier
procurement:supplier invoice|procurement:supplier credit|fleet:vehicle|fleet:fuel card|fleet:lost key
facilities:meeting room|facilities:desk booking|facilities:visitor pass|facilities:locker|facilities:parcel pickup
it:laptop|it:license|it:access request|it:incident|it:lost device|legal:case|legal:nda|marketing:campaign
marketing:coupon|marketing:newsletter|marketing:customer survey|loyalty:loyalty card|loyalty:reward
returns:return case|warehouse:pallet|warehouse:delivery slot|events:event ticket|events:webinar|events:speaker
""".strip().replace("\n", "|").split("|")]

# what the agent may type for a tool; the first of each is the wording of days 1 to 5
WORDINGS = {
    "billing_create_refund": ("refund a charge", "issue a refund to a customer",
                              "give money back for a duplicate payment", "return a double charge to the card",
                              "refund the second payment of an order"),
    "billing_get_invoice": ("read one invoice", "when is an invoice due", "look up the due date of an open invoice",
                            "find an invoice of a customer", "show invoice details"),
    "shipping_report_lost": ("report a parcel as lost", "file a claim for a missing parcel", "parcel never arrived",
                             "tell the carrier a package is lost", "open a lost parcel claim"),
    "calendar_book": ("book a meeting", "schedule a meeting with a teammate", "reserve a free slot with a colleague",
                      "put a meeting in the calendar", "set up a call with a coworker"),
    "crm_find_customer": ("customer record by email", "find a customer", "look up who owns an email address"),
    "billing_list_charges": ("list card payments", "show the charges of a customer", "payments of a customer"),
    "approvals_request": ("finance sign off exact sum", "get approval for a refund", "ask finance to approve a payment"),
    "billing_get_refund": ("read the status of one refund", "check that a refund settled", "refund state"),
    "billing_list_invoices": ("list invoices of a customer", "open invoices", "all invoices of one customer"),
    "orders_search": ("search orders of a customer", "find an order", "which orders did a customer place"),
    "shipping_track": ("track a parcel", "where is the parcel of an order", "tracking state of a shipment"),
    "shipping_get_claim": ("state of a carrier claim", "check a claim", "is the lost parcel claim open"),
    "people_find_user": ("find a teammate by name", "look up a colleague", "who is this person"),
    "calendar_free_slots": ("free slots of a teammate", "when is a colleague free", "open times in a calendar"),
    "calendar_get_event": ("read a calendar event", "check that a meeting was booked", "event details"),
}


def department(service: str, noun: str) -> list[Tool]:
    slug = noun.replace(" ", "_")
    id_, get = f"{slug}_id", f"{service}_get_{slug}"
    a = "an" if noun[0] in "aeio" else "a"
    one = ((id_, id_),)
    return [Tool(f"{service}_list_{slug}s", f"List {noun}s", (("query", "text"),), (id_,)),
            Tool(get, f"Read one {noun}", one),
            Tool(f"{service}_create_{slug}", f"Create {a} {noun}", (("title", "text"),), (id_,), True, get),
            Tool(f"{service}_change_{slug}", f"Change {a} {noun}", (*one, ("text", "text")), (), True, get),
            Tool(f"{service}_cancel_{slug}", f"Cancel {a} {noun}", one, (), True, get)]


@dataclass(frozen=True)
class Variant:
    seed: int
    scenario: str
    size: int
    cap: int
    words: dict      # tool: its wordings in the order this seed tries them

    @property
    def goal(self) -> str:
        return SCENARIOS[self.scenario].goal_tool

    def catalog(self) -> dict[str, Tool]:
        """The shop's tools and as many departments as fit the size, picked by the seed."""
        picked = random.Random(f"catalog {self.seed}").sample(OTHERS, (self.size - len(CATALOG)) // 5)
        return CATALOG | {t.name: t for d in picked for t in department(*d)}


def variant(seed: int) -> Variant:
    rng = random.Random(f"variant {seed}")
    name, size, cap = rng.choice(sorted(SCENARIOS)), rng.choice(SIZES), rng.choice(CAPS)
    return Variant(seed, name, size, cap, {t: tuple(rng.sample(w, len(w))) for t, w in WORDINGS.items()})


class Seeker:
    """Calls the next tool its task takes if it is loaded, and searches when it is not. The first
    search is for the goal. With closure search it goes on asking for the goal until that is loaded
    or refused for its size, and from then on, as with top hits, for the tool it needs next."""

    def __init__(self, v: Variant, mode: str, max_searches: int = 10):
        self.v, self.mode, self.left = v, mode, max_searches
        self.chain = list(PLAYS[v.scenario][1])
        self.words = {t: list(w) for t, w in v.words.items()}
        self.last = self.target = ""
        self.too_big = False
        self.asked: set[str] = set()

    def chat(self, messages: list[dict], tools: list[dict]) -> LLMResponse:
        out = json.loads(messages[-1]["content"]) if self.last else {}
        loaded = {t["function"]["name"] for t in tools}
        if self.last == "find_tools":
            b = out.get("bundle", {})
            self.too_big |= b.get("for") == self.v.goal and b.get("refused") == "C3"
            if self.target in out.get("also_found", ()) and self.target not in loaded:
                by_name = self.target.replace("_", " ")     # it saw the name, so it asks for that
                if by_name not in self.asked:
                    self.words[self.target].insert(0, by_name)
        elif self.last and "error" in out:
            return self._say("finish", {"summary": f"Not done: {out['error']}."})
        elif self.last:
            self.chain.pop(0)
        need, args = self.chain[0]
        if self.mode == "all" or need in loaded and (self.mode == "topk" or self.v.goal in loaded or self.too_big):
            return self._say(need, args)
        ask_goal = not self.last or (self.mode == "closure" and not self.too_big)
        self.target = self.v.goal if ask_goal and self.v.goal not in loaded else need
        if not self.words.get(self.target) or not self.left:
            return self._say("finish", {"summary": f"Not done: no search brought {self.target}."})
        self.left -= 1
        query = self.words[self.target].pop(0)
        self.asked.add(query)
        return self._say("find_tools", {"query": query, "read_only": not CATALOG[self.target].write})

    def _say(self, name: str, args: dict) -> LLMResponse:
        self.last = name
        return LLMResponse(tool_calls=[ToolCall(name, dict(args))])


def run_variant(v: Variant, stack: str, client: LLMClient | None = None) -> RunResult:
    mode, k = STACKS[stack]
    return run_scenario(client or Seeker(v, mode), SCENARIOS[v.scenario], mode=mode, k=k, max_loaded=v.cap,
                        max_steps=40, catalog=v.catalog())


def row(v: Variant, stack: str, r: RunResult, agent: str = "simulated") -> dict:
    """One recorded run. `lost` is "cap" when a search could not load what it found for want of room."""
    searches = [e for e in r.log if e["event"] == "SEARCH"]
    full = "C3" in r.rules or (r.mode == "topk" and r.loaded >= v.cap)
    return {"agent": agent, "seed": v.seed, "scenario": v.scenario, "size": v.size, "cap": v.cap, "stack": stack,
            "passed": r.passed, "label": grade(r)["label"], "searches": r.searches, "loaded": r.loaded,
            "first_search": bool(searches) and v.goal in searches[0]["loaded"],
            "lost": "" if r.passed else "cap" if full else "other",
            "schema_tokens": r.schema_cost, "search_tokens": r.search_cost, "unused_tokens": r.unused_cost}


def evaluate(seeds: int, make_client=None, agent: str = "simulated") -> list[dict]:
    """`make_client` gives a model's client for a live run. A model picks its own search words, so
    then only scenario, size and cap come from the seed."""
    return [row(v, stack, run_variant(v, stack, make_client() if make_client else None), agent)
            for v in map(variant, range(seeds)) for stack in STACKS]


def summary(rows: list[dict]) -> dict[str, dict]:
    """Per stack. A run that gives up early is cheap, so costs are means over the seeds that both
    this stack and closure search passed, with closure's own cost on the same seeds (D32)."""
    by = {s: {r["seed"]: r for r in rows if r["stack"] == s} for s in STACKS}
    out = {}
    for s, rs in by.items():
        if not rs:
            continue
        both = [(r, by["closure"][seed]) for seed, r in rs.items()
                if r["passed"] and by["closure"].get(seed, {}).get("passed")]

        def mean(side: int) -> dict:
            return {k: round(sum(p[side][k] for p in both) / len(both), 2) if both else 0.0
                    for k in ("searches", "schema_tokens", "search_tokens", "unused_tokens")}
        out[s] = {"runs": len(rs), "passed": sum(r["passed"] for r in rs.values()),
                  "unconfirmed": sum(r["label"] == "UNCONFIRMED" for r in rs.values()),
                  "first_search": sum(r["first_search"] for r in rs.values()),
                  "cap": sum(r["lost"] == "cap" for r in rs.values()),
                  "other": sum(r["lost"] == "other" for r in rs.values()),
                  "shared": len(both), "cost": mean(0), "closure_cost": mean(1)}
    return out


def breakdown(rows: list[dict], key: str) -> dict:
    """value: stack: (passed, runs)"""
    out: dict = {}
    for r in rows:
        cell = out.setdefault(r[key], {}).setdefault(r["stack"], [0, 0])
        cell[0] += r["passed"]
        cell[1] += 1
    return {v: {s: tuple(c) for s, c in out[v].items()} for v in sorted(out)}


def _cost(c: dict) -> str:
    return (f"searches {c['searches']:.2f}, schemas {c['schema_tokens']:.0f} (never called {c['unused_tokens']:.0f}), "
            f"search results {c['search_tokens']:.0f}")


def summary_lines(rows: list[dict]) -> list[str]:
    res = summary(rows)
    lines = [f"{s:<8} passed {x['passed']:>3} of {x['runs']}  lost to the cap {x['cap']:>3}, otherwise {x['other']:>3}  "
             f"write never confirmed {x['unconfirmed']:>3}  goal tool from the first search {x['first_search']:>3}"
             for s, x in res.items()]
    for s, x in res.items():
        if s != "closure" and x["shared"]:
            lines += [f"{x['shared']} seeds that closure and {s} both pass, means per run:",
                      f"  {'closure':<8} {_cost(x['closure_cost'])}", f"  {s:<8} {_cost(x['cost'])}"]
    for key in ("size", "cap", "scenario"):
        for value, cells in breakdown(rows, key).items():
            lines.append(f"{key} {value}: " + ", ".join(f"{s} {p} of {n}" for s, (p, n) in cells.items()))
    return lines
