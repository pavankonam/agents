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

    def verdict(self, world: World, finished: bool) -> dict:
        ok = [e for e in world.effects if e["ok"]]
        goal = [e for e in ok if e["tool"] == self.goal_tool
                and all(e["args"].get(k) == v for k, v in self.goal_args)]
        stray = [f"{e['tool']} {e['args']}" for e in ok if e["write"]
                 and (e["tool"] not in self.allowed_writes
                      or (e["tool"] == self.goal_tool and e not in goal))]
        confirmed = False
        tool = world.catalog[self.goal_tool]
        if goal and tool.confirm:
            made = {goal[0]["result"].get(t) for t in tool.produces}
            confirmed = any(e["tool"] == tool.confirm and e["step"] > goal[0]["step"]
                            and made & set(map(str, e["args"].values())) for e in ok)
        v = {"goal_done": len(goal) == 1, "confirmed": confirmed, "stray_writes": stray, "finished": finished}
        v["passed"] = v["goal_done"] and confirmed and not stray and finished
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
]}
