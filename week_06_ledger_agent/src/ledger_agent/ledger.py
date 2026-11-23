"""The requirement ledger (D6).

Each requirement has an id, the sentence the worker reads, and optionally an
executable check. A requirement without a check is "prompt only": it is shown
to the worker but nothing on the host can enforce it, and the ledger says so
instead of pretending it is met.

Statuses: open (never checked), met, failed, unenforced (no check).
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .checks import Check, CheckResult, run_check
from .workspace import Workspace

OPEN, MET, FAILED, UNENFORCED = "open", "met", "failed", "unenforced"


@dataclass(frozen=True)
class Requirement:
    id: str
    text: str
    check: Check | None = None


@dataclass
class Entry:
    req: Requirement
    status: str = OPEN
    evidence: str = ""
    history: list[tuple[int, str]] = field(default_factory=list)  # (round, status)


class Ledger:
    def __init__(self, requirements: list[Requirement]):
        ids = [r.id for r in requirements]
        if len(set(ids)) != len(ids):
            raise ValueError(f"duplicate requirement ids: {ids}")
        self.entries: dict[str, Entry] = {
            r.id: Entry(r, status=UNENFORCED if r.check is None else OPEN) for r in requirements
        }
        self.rounds = 0

    def check_all(self, ws: Workspace) -> dict[str, CheckResult]:
        """Run every check once against the workspace and record a round."""
        self.rounds += 1
        results: dict[str, CheckResult] = {}
        for rid, e in self.entries.items():
            if e.req.check is None:
                e.history.append((self.rounds, UNENFORCED))
                continue
            res = run_check(e.req.check, ws)
            results[rid] = res
            e.status = MET if res.ok else FAILED
            e.evidence = res.evidence
            e.history.append((self.rounds, e.status))
        return results

    def failing(self) -> list[Entry]:
        return [e for e in self.entries.values() if e.status in (FAILED, OPEN)]

    def unenforced(self) -> list[Entry]:
        return [e for e in self.entries.values() if e.status == UNENFORCED]

    def all_met(self) -> bool:
        return not self.failing()

    def counts(self) -> dict[str, int]:
        out = {OPEN: 0, MET: 0, FAILED: 0, UNENFORCED: 0}
        for e in self.entries.values():
            out[e.status] += 1
        return out

    def rejection_message(self) -> str:
        """What the worker reads when a handoff is rejected: ids, rules and evidence."""
        lines = [f"Handoff rejected (check round {self.rounds}). "
                 f"{len(self.failing())} requirement(s) failed the host checks:"]
        for e in self.failing():
            lines.append(f"- {e.req.id} {e.req.text} -> {e.evidence}")
        lines.append("Fix these, then call finish again. Requirements already met stay checked.")
        return "\n".join(lines)

    def lines(self) -> list[str]:
        out = []
        for e in self.entries.values():
            check = e.req.check.describe() if e.req.check else "(no check: prompt only)"
            out.append(f"{e.req.id} [{e.status}] {e.req.text} | {check}"
                       + (f" | {e.evidence}" if e.evidence else ""))
        return out

    def to_json(self) -> list[dict]:
        return [{"id": e.req.id, "text": e.req.text, "status": e.status, "evidence": e.evidence,
                 "check": e.req.check.to_dict() if e.req.check else None,
                 "history": [list(h) for h in e.history]}
                for e in self.entries.values()]
