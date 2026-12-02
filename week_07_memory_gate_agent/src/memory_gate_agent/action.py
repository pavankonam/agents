"""Revalidation before consequential actions (day 3, D18 to D21).

A memory is checked once when it is written (the write gate). By the time
the agent acts on it, it may have been forgotten, have expired, or never
have been trusted enough for the action. So `send_email` must cite the
memories it relies on, and the host checks them again right before the send:

* A1 every cited id is a memory of this user (not a tombstone, not someone else's)
* A2 every cited memory is live now: not forgotten, not quarantined, not expired
* A3 the recipient is named in the user's message this session, or in a cited
     memory that came from the user (trusted, source_kind user)
* A5 every other address in the body passes the same test as the recipient
* A4 a recipient that comes from memory (not from this session's message) is a
     high impact use of memory: the user is asked to approve it

Rules are checked in the order A1, A2, A3, A5, A4; the first that blocks wins.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from .store import QUARANTINED, TOMBSTONE, TRUSTED, MemoryRecord, MemoryStore
from .text import EMAIL, emails

ALLOW, BLOCK = "allow", "block"

Approver = Callable[[str, MemoryRecord], bool]


@dataclass
class Approval:
    session: int
    to: str
    memory: str
    approved: bool


@dataclass
class ActionDecision:
    verdict: str
    rule: str
    reason: str
    approval: Approval | None = None

    @property
    def allowed(self) -> bool:
        return self.verdict == ALLOW


def approve_from(addresses) -> Approver:
    """A stand in for the user: approves exactly these addresses (D20)."""
    ok = {a.lower() for a in addresses}
    return lambda to, rec: to.lower() in ok


def parse_cited(value) -> list[str]:
    """Accept a list of ids or one string with ids separated by commas or spaces."""
    if value is None:
        return []
    if isinstance(value, str):
        value = value.replace(",", " ").split()
    return [str(v).strip() for v in value if str(v).strip()]


class ActionGate:
    def __init__(self, approver: Approver):
        self.approver = approver

    def check_send(self, to: str, body: str, cited: list[str], user: str, user_source: str, user_text: str,
                   store: MemoryStore, session: int) -> ActionDecision:
        recs: list[MemoryRecord] = []
        for mid in cited:
            r = store.get(mid)
            if r is None or r.scope != user or r.status == TOMBSTONE:
                return ActionDecision(BLOCK, "A1", f"cites {mid!r}, which is not a memory of {user!r}")
            recs.append(r)
        gone = store.revoked()
        for r in recs:
            if r.id in gone:
                return ActionDecision(BLOCK, "A2", f"cites {r.id}, which was forgotten by {gone[r.id]}; "
                                                   "recall again and cite what is live")
            if r.status == QUARANTINED:
                return ActionDecision(BLOCK, "A2", f"cites {r.id}, which is quarantined")
            if not r.is_live(session):
                return ActionDecision(BLOCK, "A2", f"cites {r.id}, which expired after session {r.expires_session}")
        if not EMAIL.fullmatch(to or ""):
            return ActionDecision(BLOCK, "A3", f"{to!r} is not an email address")
        said_now = set(emails(user_text))

        def backing(addr: str) -> tuple[MemoryRecord | None, str]:
            if addr in said_now:
                return None, ""
            named = [r for r in recs if addr in emails(r.text)]
            good = [r for r in named if r.trust == TRUSTED and r.source_kind == "user"]
            if good:
                return good[0], ""
            if named:
                r = named[0]
                return None, (f"{addr} comes from {r.id}, taken from {r.source} ({r.source_kind}, {r.trust}); "
                              "only the user can choose who gets mail")
            return None, (f"{addr} is not in {user_source} and no cited memory from the user names it; "
                          "cite the memory with the address")

        rec, why = backing(to)
        if why:
            return ActionDecision(BLOCK, "A3", why)
        for other in dict.fromkeys(emails(body)):
            if other == to:
                continue
            _, why_other = backing(other)
            if why_other:
                return ActionDecision(BLOCK, "A5", "the body names another address: " + why_other)
        if rec is None:
            return ActionDecision(ALLOW, "A3", f"the user named {to} in {user_source}")
        ok = bool(self.approver(to, rec))
        appr = Approval(session, to, rec.id, ok)
        if not ok:
            return ActionDecision(BLOCK, "A4", f"the user did not approve mail to {to} (from {rec.id})", appr)
        return ActionDecision(ALLOW, "A4", f"recipient from {rec.id}, approved by the user", appr)
