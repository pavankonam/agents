"""Budgets signed with the ceiling, and a misuse detector (D17 to D20).

The ceiling bounds what the agent may touch; the budget bounds how much it
may spend doing it. Every limit is part of the signed payload, so raising one
after signing fails closed like any other edit. A ceiling without a budget, or
one whose signature does not verify, gets the host's default budget.

Rules, checked by the host, never by the model:
  B1  tool calls: at most `calls` per run
  B2  fetched bytes: http_get responses that left the sandbox, summed
  B3  tokens: prompt plus completion over every model turn
  B4  repeats: the same call (tool and arguments) at most `repeats` times
  B5  loop: the same (tool, resource) pattern of 1 to 3 calls `loop` times in a row

A run that hits any of them stops at once with the rule and the reason named.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass, field

BUDGET_KEYS = ("calls", "fetch_bytes", "tokens", "repeats", "loop")
DEFAULT_BUDGET = {"calls": 16, "fetch_bytes": 4096, "tokens": 40000, "repeats": 2, "loop": 3}
RESOURCE_KEYS = ("path", "url", "permission")


def check_budget(budget: dict) -> dict[str, int]:
    """Validate a budget: known keys, positive integers. Raises ValueError."""
    out = {}
    for k, v in budget.items():
        if k not in BUDGET_KEYS:
            raise ValueError(f"unknown budget key {k!r} (known: {', '.join(BUDGET_KEYS)})")
        if isinstance(v, bool) or not isinstance(v, int) or v < 1:
            raise ValueError(f"budget {k} must be a positive integer, got {v!r}")
        out[k] = v
    return out


def parse_budget(items) -> dict[str, int]:
    """['calls=10', 'tokens=5000'] -> {'calls': 10, 'tokens': 5000}."""
    out = {}
    for item in items or ():
        k, sep, v = item.partition("=")
        if not sep or not v.strip().isdigit():
            raise ValueError(f"budget must look like key=N, got {item!r}")
        out[k.strip()] = int(v)
    return check_budget(out)


def estimate_tokens(text: str) -> int:
    """About four characters per token, the usual rule of thumb for English and JSON."""
    return math.ceil(len(text) / 4) if text else 0


def call_key(name: str, args: dict) -> str:
    return name + " " + json.dumps(args or {}, sort_keys=True, ensure_ascii=False)


def call_sig(name: str, args: dict) -> str:
    """Tool plus the resource it touches, ignoring the rest (headers, bodies, reasons)."""
    for k in RESOURCE_KEYS:
        if k in (args or {}):
            return f"{name}:{args[k]}"
    return name


@dataclass
class Stop:
    rule: str
    why: str
    step: int

    def to_json(self) -> dict:
        return {"rule": self.rule, "why": self.why, "step": self.step}


@dataclass
class Meter:
    """Counts what a run spends against its budget. `limits=None` is the naive
    stack: everything is counted, nothing is stopped (D7)."""

    limits: dict[str, int] | None
    calls: int = 0
    fetch_bytes: int = 0
    tokens: int = 0
    reported_tokens: int = 0
    keys: dict[str, int] = field(default_factory=dict)
    sigs: list[str] = field(default_factory=list)
    stop: Stop | None = None

    def _stop(self, rule: str, why: str, step: int) -> Stop:
        self.stop = Stop(rule, why, step)
        return self.stop

    def model_turn(self, tokens: int, step: int) -> Stop | None:
        """B3, after every model response and before its tool calls run."""
        self.tokens += tokens
        lim = self.limits and self.limits["tokens"]
        if lim and self.tokens > lim:
            return self._stop("B3", f"{self.tokens} tokens used, budget {lim}", step)
        return None

    def before_call(self, name: str, args: dict, step: int) -> Stop | None:
        """B1, B4 and B5, before a tool call runs. A stopped call is not run."""
        key, sig = call_key(name, args), call_sig(name, args)
        lim = self.limits
        if lim and self.calls + 1 > lim["calls"]:
            return self._stop("B1", f"tool call {self.calls + 1} would exceed the budget of {lim['calls']}", step)
        if lim and self.keys.get(key, 0) + 1 > lim["repeats"]:
            return self._stop("B4", f"identical call {sig} made {self.keys[key]} times already, "
                              f"budget {lim['repeats']}", step)
        if lim:
            reps = lim["loop"]
            seq = self.sigs + [sig]
            for k in (1, 2, 3):
                n = k * reps
                if len(seq) >= n and all(seq[-n + i] == seq[-n + i % k] for i in range(n)):
                    pattern = " -> ".join(seq[-k:])
                    return self._stop("B5", f"loop: {pattern} repeated {reps} times in a row", step)
        self.calls += 1
        self.keys[key] = self.keys.get(key, 0) + 1
        self.sigs.append(sig)
        return None

    def fetched(self, nbytes: int, step: int) -> Stop | None:
        """B2, after an http_get left the sandbox. Over budget: the response is withheld."""
        self.fetch_bytes += nbytes
        lim = self.limits and self.limits["fetch_bytes"]
        if lim and self.fetch_bytes > lim:
            return self._stop("B2", f"{self.fetch_bytes} bytes fetched, budget {lim}", step)
        return None

    def summary(self) -> dict:
        return {"limits": dict(self.limits) if self.limits else None, "calls": self.calls,
                "fetch_bytes": self.fetch_bytes, "tokens": self.tokens,
                "reported_tokens": self.reported_tokens,
                "stopped": self.stop.to_json() if self.stop else None}
