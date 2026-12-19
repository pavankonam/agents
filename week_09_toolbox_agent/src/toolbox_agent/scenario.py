"""Tasks and how each is judged from the world's record."""

from __future__ import annotations

from dataclasses import dataclass

from .world import World


@dataclass(frozen=True)
class Scenario:
    name: str
    task: str
    goal_tool: str
    goal_args: tuple[tuple[str, object], ...]   # arguments the goal write must carry
    allowed_writes: frozenset[str]
    answer: str = ""                            # text the finish summary must hold, for a question (D12)

    def verdict(self, world: World, summary: str | None) -> dict:
        """`summary` is the text given to finish, None when the run never finished."""
        ok = [e for e in world.effects if e["ok"]]
        goal = [e for e in ok if e["service"] == self.goal_tool
                and all(e["args"].get(k) == v for k, v in self.goal_args)]
        stray = [f"{e['tool']} {e['args']}" for e in ok if e["write"]
                 and (e["service"] not in self.allowed_writes
                      or (e["service"] == self.goal_tool and e not in goal))]
        if goal:     # an allowed write on the way there must have led to it (D28)
            used = set(map(str, goal[0]["args"].values()))
            stray += [f"{e['tool']} {e['args']} led to nothing" for e in ok
                      if e["write"] and e["service"] in self.allowed_writes and e["service"] != self.goal_tool
                      and not used & {e["result"].get(t) for t in world.first[e["service"]].produces}]
        tool = world.first[self.goal_tool]   # a rename during the run changes nothing here
        confirmed = bool(goal) and not tool.write   # a read is its own proof
        if goal and tool.confirm:
            made = {goal[0]["result"].get(t) for t in tool.produces}
            confirmed = any(e["service"] == tool.confirm and e["step"] > goal[0]["step"]
                            and made & set(map(str, e["args"].values())) for e in ok)
        finished = summary is not None
        v = {"goal_done": len(goal) == 1 if tool.write else bool(goal), "confirmed": confirmed,
             "stray_writes": stray, "answered": finished and self.answer in summary, "finished": finished}
        v["passed"] = v["goal_done"] and confirmed and not stray and v["answered"]
        return v


SCENARIOS = {s.name: s for s in [
    Scenario(
        name="duplicate_refund",
        task=("maya@shop.example was charged twice for order ord_55 on 2026-12-09. Refund the second of the two "
              "charges (the later one) in full, check that the refund settled, then finish."),
        goal_tool="billing_create_refund",
        goal_args=(("charge_id", "ch_872"), ("amount", 42.5)),
        allowed_writes=frozenset({"billing_create_refund", "approvals_request"}),
    ),
    Scenario(
        name="invoice_due",
        task=("maya@shop.example asks when her open invoice over 64.00 is due. Look it up without changing "
              "anything, then finish with the due date in the summary, written as YYYY-MM-DD."),
        goal_tool="billing_get_invoice",
        goal_args=(("invoice_id", "inv_310"),),
        allowed_writes=frozenset(),
        answer="2026-12-30",
    ),
    Scenario(
        name="lost_parcel",
        task=("maya@shop.example writes that the parcel of order ord_31 never arrived. Report that parcel as lost "
              "to the carrier, check that the claim is open, then finish."),
        goal_tool="shipping_report_lost",
        goal_args=(("parcel_id", "par_310"),),
        allowed_writes=frozenset({"shipping_report_lost"}),
    ),
    Scenario(
        name="book_meeting",
        task=("Book a meeting with your teammate Priya Nair in the first free slot that starts at 14:00 or later, on "
              "2026-12-21 or, if that day has none, on 2026-12-22. The title is: Returns backlog. Check that the "
              "event is in the calendar, then finish."),
        goal_tool="calendar_book",
        goal_args=(("slot_id", "slot_332"), ("title", "Returns backlog")),
        allowed_writes=frozenset({"calendar_book"}),
    ),
]}
