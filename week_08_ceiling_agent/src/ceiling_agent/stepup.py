"""Step up to a human, and ceilings that expire (D21 to D24).

A request outside the signed ceiling is refused E3. With an approver attached,
the host can instead send it to a (simulated) human, who either declines it or
raises the ceiling for that one permission. A raise is its own signed record,
chained to the ceiling's signature, and lasts a fixed number of steps. Every
ask is audited with who decided, what, and why.

Rules, checked by the host:
  S1  only a request refused for being outside the ceiling (E3) is sent up,
      and only with a reason; a ceiling that fails E1 or E7 is never raised
  S2  the approver decides: APPROVE signs a raise, DECLINE refuses with the why
  S3  at most `max_asks` step ups per run, so a model cannot nag a human
  S4  a raise expires `ttl` steps after it was signed; grants that only the
      raise covered are revoked (EXPIRE) and the permission is outside again
  E7  a ceiling past its signed `expires` time grants nothing (and binds no secret)
"""

from __future__ import annotations

import hashlib
import hmac
import json
from dataclasses import dataclass, field
from datetime import datetime, timezone

from .policy import DEFAULT_KEY, Permission, covers


def parse_time(text: str) -> datetime:
    """ISO 8601, with Z or an offset; a naive time is taken as UTC."""
    t = datetime.fromisoformat(text.strip().replace("Z", "+00:00"))
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


@dataclass
class Raise:
    """One permission added above the ceiling by a named approver, for `ttl` steps."""

    permission: Permission
    approver: str
    why: str
    request_reason: str
    step: int
    ttl: int
    parent: str  # the signature of the ceiling it raises (a chain, D22)
    signature: str = ""
    expired_step: int | None = None

    def payload(self) -> bytes:
        body = {"permission": str(self.permission), "approver": self.approver, "why": self.why,
                "step": self.step, "ttl": self.ttl, "parent": self.parent}
        return json.dumps(body, sort_keys=True, separators=(",", ":")).encode()

    def sign(self, key: str = DEFAULT_KEY) -> "Raise":
        self.signature = hmac.new(key.encode(), self.payload(), hashlib.sha256).hexdigest()
        return self

    def verify(self, parent: str, key: str = DEFAULT_KEY) -> bool:
        if not self.signature or self.parent != parent:
            return False
        want = hmac.new(key.encode(), self.payload(), hashlib.sha256).hexdigest()
        return hmac.compare_digest(want, self.signature)

    def live(self, step: int) -> bool:
        return self.expired_step is None and step - self.step <= self.ttl


@dataclass
class Approver:
    """A simulated human. Approves a permission only if one of its own patterns
    covers it (same rule as the ceiling, D4); declines everything else."""

    name: str
    approve: dict[str, str] = field(default_factory=dict)  # pattern -> why it is fine
    decline_why: str = "not needed for this task"
    ttl: int = 5
    asked: list[str] = field(default_factory=list)

    def decide(self, perm: Permission, reason: str) -> tuple[bool, str]:
        self.asked.append(str(perm))
        for pat, why in self.approve.items():
            if covers(Permission.parse(pat), perm):
                return True, why
        return False, self.decline_why


def rubber_stamp(ttl: int = 5) -> Approver:
    """An approver who says yes to anything: the step up is only as good as the human (D24)."""
    return Approver(name="rubber_stamp", approve={f"{a}:*": "looks fine"
                                                  for a in ("read_file", "write_file", "http_get", "http_post")},
                    ttl=ttl)
