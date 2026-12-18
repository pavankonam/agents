"""Outages of the simulated services, and what the host learns about them from the
calls of this run. The host never sees the outage plan, only failed calls (D15)."""

from __future__ import annotations

import random
from collections import Counter

from .catalog import Tool

# tool name: how many of its first calls fail; None means it never works
Outages = dict[str, "int | None"]


def seeded_outages(catalog: dict[str, Tool], seed: int, rate: float = 0.15) -> Outages:
    """Each tool is hit with probability `rate`; half of the hits last, the others pass after 1 to 3 calls."""
    rng = random.Random(f"outages {seed}")
    out: Outages = {}
    for name in sorted(catalog):
        hit, lasts, calls = rng.random() < rate, rng.random() < 0.5, rng.randint(1, 3)
        if hit:
            out[name] = None if lasts else calls
    return out


class Health:
    """Counts per tool. A tool is down after `limit` service failures in a row; one answer clears it."""

    def __init__(self, limit: int = 2):
        self.limit = limit
        self.ok: Counter[str] = Counter()
        self.failed: Counter[str] = Counter()
        self.streak: Counter[str] = Counter()

    def record(self, name: str, result: dict) -> None:
        rule = result.get("rule")
        if rule == "V1":      # refused by the host's own check, the service was never asked
            return
        if rule == "O1":
            self.failed[name] += 1
            self.streak[name] += 1
        else:                 # a V2 refusal is an answer too: the service works, the request was wrong
            self.ok[name] += 1
            self.streak[name] = 0

    @property
    def down(self) -> frozenset[str]:
        return frozenset(n for n, c in self.streak.items() if c >= self.limit)

    def counts(self, name: str) -> str:
        return f"{self.failed[name]} of {self.failed[name] + self.ok[name]} calls failed, last {self.streak[name]} in a row"
