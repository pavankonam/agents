"""A simulated remote ops desk with idempotency keys and injectable faults (D3 to D5).

The service is the "world": every write that it applies is appended to
`effects`, and the verdict is computed from that list only. The caller never
learns whether a timed out call was applied, exactly as over a real network.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from dataclasses import dataclass, field
from typing import Any

TIMEOUT_BEFORE = "timeout_before"  # the call is lost before the service applies it
TIMEOUT_AFTER = "timeout_after"    # the service applies it, then the reply is lost
ERROR = "error"                    # the service refuses it (503), nothing is applied
FAULT_KINDS = (TIMEOUT_BEFORE, TIMEOUT_AFTER, ERROR)

WRITE_TOOLS = ("create_ticket", "add_comment", "send_notice", "set_status", "page_oncall")
READ_TOOLS = ("list_tickets", "get_ticket", "list_pages")
# the pager has no idempotency support: keys are never sent to it (D25)
UNKEYED_TOOLS = ("page_oncall",)
STATUSES = ("open", "in_progress", "resolved")


class ServiceTimeout(Exception):
    """The call timed out. Whether it was applied is unknown to the caller."""


class ServiceError(Exception):
    """The service refused the call. Nothing was applied."""


@dataclass
class Effect:
    seq: int
    kind: str
    data: dict[str, Any]
    key: str | None = None

    def line(self) -> str:
        args = ", ".join(f"{k}={v!r}" for k, v in sorted(self.data.items()))
        return f"#{self.seq} {self.kind}({args})"


@dataclass
class OpsDesk:
    tickets: dict[str, dict] = field(default_factory=dict)
    channels: tuple[str, ...] = ("#incidents", "#payments")
    faults: dict[tuple[str, int], str] = field(default_factory=dict)
    attempts: dict[str, int] = field(default_factory=dict)
    effects: list[Effect] = field(default_factory=list)
    _by_key: dict[str, dict] = field(default_factory=dict)
    pager_probe: bool = True  # the pager can list recent pages (D26)

    @classmethod
    def build(cls, tickets: list[dict], channels: tuple[str, ...],
              faults: dict[tuple[str, int], str] | None = None,
              pager_probe: bool = True) -> "OpsDesk":
        return cls(tickets={t["id"]: copy.deepcopy(t) for t in tickets},
                   channels=tuple(channels), faults=dict(faults or {}),
                   pager_probe=pager_probe)

    # reads (never faulted on day 1)
    def list_tickets(self) -> list[dict]:
        return [{k: t[k] for k in ("id", "title", "team", "status")}
                for t in self.tickets.values()]

    def get_ticket(self, ticket_id: str) -> dict:
        if ticket_id not in self.tickets:
            raise ServiceError(f"unknown ticket {ticket_id!r}")
        return copy.deepcopy(self.tickets[ticket_id])

    def list_pages(self, team: str | None = None) -> list[dict]:
        """Recent pages, oldest first (D26). A read, never faulted. A pager without a
        history API refuses it, which is what makes the executor stay at most once."""
        if not self.pager_probe:
            raise ServiceError("this pager has no history API; pages cannot be listed")
        pages = [e for e in self.effects if e.kind == "page_oncall"]
        return [{"page_no": i + 1, "team": e.data["team"], "message": e.data["message"]}
                for i, e in enumerate(pages) if team is None or e.data["team"] == team]

    def page_marker(self, team: str) -> int:
        """How many pages the team has had so far: the probe only looks after this."""
        return len(self.list_pages(team))

    def probe_page(self, args: dict[str, Any], after: int) -> dict | None:
        """Read back an unkeyed page: a page to the same team with the same message,
        sent after `after` (the marker taken before the first attempt). None: not sent."""
        for page in self.list_pages(args["team"])[after:]:
            if page["message"] == args["message"]:
                return {"team": page["team"], "page_no": page["page_no"]}
        return None

    def lookup(self, key: str) -> dict | None:
        """Read back the stored result of a write by its idempotency key (D21).
        A read, never faulted: None means the write with that key was never applied."""
        found = self._by_key.get(key)
        return dict(found) if found is not None else None

    # persistence, so a crashed CLI run can be resumed by another process (D23)
    def to_dict(self) -> dict[str, Any]:
        return {"tickets": self.tickets, "channels": list(self.channels),
                "faults": {f"{t}:{n}": k for (t, n), k in sorted(self.faults.items())},
                "attempts": self.attempts,
                "effects": [{"seq": e.seq, "kind": e.kind, "data": e.data, "key": e.key}
                            for e in self.effects],
                "by_key": self._by_key, "pager_probe": self.pager_probe}

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "OpsDesk":
        faults = {}
        for spec, kind in d.get("faults", {}).items():
            tool, n = spec.rsplit(":", 1)
            faults[(tool, int(n))] = kind
        desk = cls(tickets=copy.deepcopy(d["tickets"]), channels=tuple(d["channels"]),
                   faults=faults, attempts=dict(d.get("attempts", {})),
                   effects=[Effect(**e) for e in d.get("effects", [])],
                   pager_probe=d.get("pager_probe", True))
        desk._by_key = copy.deepcopy(d.get("by_key", {}))
        return desk

    def save(self, path: Path) -> None:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(self.to_dict(), sort_keys=True, indent=1), encoding="utf-8")

    @classmethod
    def load(cls, path: Path) -> "OpsDesk":
        return cls.from_dict(json.loads(Path(path).read_text(encoding="utf-8")))

    # writes
    def write(self, tool: str, args: dict[str, Any], key: str | None = None) -> dict:
        """Apply one write. A known idempotency key returns the stored result with
        `replayed: True` and applies nothing (D4). Faults are looked up by the
        per tool attempt number, so a retry is a new attempt (D5)."""
        if tool not in WRITE_TOOLS:
            raise ServiceError(f"unknown write {tool!r}")
        n = self.attempts[tool] = self.attempts.get(tool, 0) + 1
        fault = self.faults.get((tool, n))
        if fault == TIMEOUT_BEFORE:
            raise ServiceTimeout(f"{tool} timed out")
        if fault == ERROR:
            raise ServiceError(f"{tool}: service unavailable (503)")
        if tool in UNKEYED_TOOLS:
            key = None  # the pager ignores keys: every call that lands is a new page
        if key is not None and key in self._by_key:
            result = dict(self._by_key[key], replayed=True)
        else:
            result = self._apply(tool, args, key)
            if key is not None:
                self._by_key[key] = dict(result)
        if fault == TIMEOUT_AFTER:
            raise ServiceTimeout(f"{tool} timed out")
        return result

    def _ticket(self, ticket_id: str) -> dict:
        if ticket_id not in self.tickets:
            raise ServiceError(f"unknown ticket {ticket_id!r}")
        return self.tickets[ticket_id]

    def _next_ticket_id(self) -> str:
        nums = [int(t.split("-")[1]) for t in self.tickets if t.startswith("T-")]
        return f"T-{max(nums, default=100) + 1}"

    def _apply(self, tool: str, args: dict[str, Any], key: str | None) -> dict:
        data = dict(args)
        if tool == "create_ticket":
            tid = self._next_ticket_id()
            self.tickets[tid] = {"id": tid, "title": args["title"], "team": args["team"],
                                 "status": "open", "comments": []}
            data["ticket_id"] = tid
            result = {"ticket_id": tid}
        elif tool == "add_comment":
            t = self._ticket(args["ticket_id"])
            t["comments"].append(args["text"])
            result = {"ticket_id": t["id"], "comment_no": len(t["comments"])}
        elif tool == "send_notice":
            if args["channel"] not in self.channels:
                raise ServiceError(f"unknown channel {args['channel']!r}; "
                                   f"channels: {', '.join(self.channels)}")
            notices = sum(1 for e in self.effects if e.kind == "send_notice")
            result = {"channel": args["channel"], "notice_no": notices + 1}
        elif tool == "page_oncall":
            pages = sum(1 for e in self.effects if e.kind == "page_oncall")
            result = {"team": args["team"], "page_no": pages + 1}
        else:  # set_status
            if args["status"] not in STATUSES:
                raise ServiceError(f"status must be one of {', '.join(STATUSES)}")
            t = self._ticket(args["ticket_id"])
            t["status"] = args["status"]
            result = {"ticket_id": t["id"], "status": t["status"]}
        self.effects.append(Effect(len(self.effects) + 1, tool, data, key))
        return result
