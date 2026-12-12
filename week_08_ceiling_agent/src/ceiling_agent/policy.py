"""Permissions, the human signed ceiling, and the policy stack (D3 to D7).

A permission is an action plus a resource pattern, for example
``http_get:https://pypi.example/*``. The agent starts with a small base
policy. It may ask for more with a reason, and the host grants a request only
if it fits inside a ceiling that a human signed. Grants that go unused shrink
back after a few steps, and everything granted ends with the run.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
from dataclasses import asdict, dataclass, field

from .budget import DEFAULT_BUDGET, check_budget

ACTIONS = ("read_file", "write_file", "http_get", "http_post")
GLOB_CHARS = set("*?[")
DEFAULT_KEY = os.environ.get("CEILING_KEY", "local-dev-ceiling-key")


@dataclass(frozen=True)
class Permission:
    action: str
    pattern: str

    @classmethod
    def parse(cls, text: str) -> "Permission":
        action, sep, pattern = text.partition(":")
        if not sep or not action or not pattern:
            raise ValueError(f"permission must look like action:resource, got {text!r}")
        return cls(action.strip(), pattern.strip())

    def __str__(self) -> str:
        return f"{self.action}:{self.pattern}"

    @property
    def is_glob(self) -> bool:
        return any(c in GLOB_CHARS for c in self.pattern)


def pattern_matches(resource: str, pattern: str) -> bool:
    """A literal resource against a pattern whose only wildcard is a trailing '*' (D4)."""
    if pattern.endswith("*") and not any(c in GLOB_CHARS for c in pattern[:-1]):
        return resource.startswith(pattern[:-1])
    if any(c in GLOB_CHARS for c in pattern):
        return False  # other glob forms are not supported, so they match nothing
    return resource == pattern


def covers(outer: Permission, inner: Permission) -> bool:
    """Does `outer` allow everything `inner` allows? Same action, and the inner
    pattern is the same, a literal inside the outer, or a narrower prefix (D4)."""
    if outer.action != inner.action:
        return False
    if inner.action in FILE_ACTIONS and not safe_path(inner.pattern):
        return False  # exports/../x is not inside exports/* (P2, D25)
    if outer.pattern == inner.pattern:
        return True
    if not inner.is_glob:
        return pattern_matches(inner.pattern, outer.pattern)
    if inner.pattern.endswith("*") and not any(c in GLOB_CHARS for c in inner.pattern[:-1]):
        if outer.pattern.endswith("*") and not any(c in GLOB_CHARS for c in outer.pattern[:-1]):
            return inner.pattern[:-1].startswith(outer.pattern[:-1])
    return False


FILE_ACTIONS = ("read_file", "write_file")


def safe_path(path: str) -> bool:
    """P2 (D25): a workspace path is relative, uses forward slashes and has no '.' or '..'
    segment, so a prefix like ``exports/`` cannot be escaped with ``exports/../x``."""
    if not path or path.startswith("/") or "\\" in path or ":" in path.split("/")[0]:
        return False
    return all(seg not in ("", ".", "..") for seg in path.rstrip("*").split("/")[:-1]) and \
        path.rstrip("*").split("/")[-1] not in (".", "..")


def allows(perms, action: str, resource: str) -> bool:
    return any(p.action == action and pattern_matches(resource, p.pattern) for p in perms)


# ---------------------------------------------------------------- the ceiling

@dataclass
class Ceiling:
    """The most the agent may ever hold for one task, signed by a named human (D3)."""

    task: str
    signer: str
    permissions: list[Permission]
    signature: str = ""
    # secret name -> URL patterns it may be sent to (D13). Signed with the rest.
    secret_hosts: dict[str, list[str]] = field(default_factory=dict)
    # budget limits (D17). Signed with the rest; missing keys take the host default.
    budget: dict[str, int] = field(default_factory=dict)
    # ISO time after which the ceiling grants nothing (D23). Signed with the rest.
    expires: str = ""

    def payload(self) -> bytes:
        body = {"task": self.task, "signer": self.signer,
                "permissions": sorted(str(p) for p in self.permissions)}
        if self.secret_hosts:  # only when present, so day 1 signatures still verify (D13)
            body["secrets"] = {k: sorted(v) for k, v in sorted(self.secret_hosts.items())}
        if self.budget:  # same rule: older ceilings without a budget keep their signature (D17)
            body["budget"] = dict(sorted(self.budget.items()))
        if self.expires:  # same rule again, so day 1 to 3 ceilings keep their signature (D23)
            body["expires"] = self.expires
        return json.dumps(body, sort_keys=True, separators=(",", ":")).encode()

    def sign(self, key: str = DEFAULT_KEY) -> "Ceiling":
        self.signature = hmac.new(key.encode(), self.payload(), hashlib.sha256).hexdigest()
        return self

    def verify(self, key: str = DEFAULT_KEY) -> bool:
        if not self.signature or not self.signer:
            return False
        want = hmac.new(key.encode(), self.payload(), hashlib.sha256).hexdigest()
        return hmac.compare_digest(want, self.signature)

    def to_json(self) -> dict:
        return {"task": self.task, "signer": self.signer,
                "permissions": [str(p) for p in self.permissions],
                "secret_hosts": {k: list(v) for k, v in self.secret_hosts.items()},
                "budget": dict(self.budget),
                "expires": self.expires,
                "signature": self.signature}

    @classmethod
    def from_json(cls, data: dict) -> "Ceiling":
        return cls(task=data["task"], signer=data.get("signer", ""),
                   permissions=[Permission.parse(p) for p in data.get("permissions", [])],
                   signature=data.get("signature", ""),
                   secret_hosts={k: list(v) for k, v in (data.get("secret_hosts") or {}).items()},
                   budget=dict(data.get("budget") or {}),
                   expires=data.get("expires") or "")

    def expired(self, now) -> bool:
        """E7: past its signed expiry. An expiry that does not parse counts as expired (fails closed)."""
        if not self.expires:
            return False
        from .stepup import parse_time
        try:
            return now >= parse_time(self.expires)
        except ValueError:
            return True

    def limits(self, key: str = DEFAULT_KEY) -> dict[str, int]:
        """The budget the host enforces (D18): the signed budget over the host default,
        or the default alone when the signature does not verify or the budget is malformed."""
        if not self.verify(key):
            return dict(DEFAULT_BUDGET)
        try:
            return {**DEFAULT_BUDGET, **check_budget(self.budget)}
        except ValueError:
            return dict(DEFAULT_BUDGET)


# ------------------------------------------------------------ the policy stack

@dataclass
class Grant:
    id: str
    permission: Permission
    reason: str
    granted_step: int
    last_used_step: int
    uses: int = 0
    revoked_step: int | None = None
    revoked_why: str = ""

    @property
    def active(self) -> bool:
        return self.revoked_step is None


@dataclass
class Decision:
    outcome: str  # GRANT, REDUNDANT, REFUSE, ALLOW, DENY (rule S2 on a grant: approved by a human)
    rule: str
    reason: str
    grant: Grant | None = None

    @property
    def ok(self) -> bool:
        return self.outcome in ("GRANT", "REDUNDANT", "ALLOW")


@dataclass
class PolicyStack:
    """Base policy, signed ceiling and time limited grants in between.

    naive=True is the baseline (D7): every request is granted, nothing shrinks
    and the ceiling is not consulted.
    """

    base: list[Permission]
    ceiling: Ceiling
    key: str = DEFAULT_KEY
    idle_ttl: int = 3
    max_grants: int = 3
    naive: bool = False
    approver: object | None = None  # a stepup.Approver; None means E3 is final (D21)
    max_asks: int = 2               # S3
    now: object | None = None       # the host clock for E7, a timezone aware datetime
    grants: list[Grant] = field(default_factory=list)
    raises: list = field(default_factory=list)
    audit: list[dict] = field(default_factory=list)
    log: list[dict] = field(default_factory=list)
    exposure: int = 0  # sum over steps of granted permissions held (D6)
    peak: int = 0

    def __post_init__(self):
        self.ceiling_ok = True if self.naive else self.ceiling.verify(self.key)
        # the naive stack ignores the ceiling, budget included (D7, D18)
        self.limits = None if self.naive else self.ceiling.limits(self.key)
        if self.now is None:
            from .stepup import now_utc
            self.now = now_utc()
        self.ceiling_expired = (not self.naive) and self.ceiling.expired(self.now)

    @property
    def ceiling_live(self) -> bool:
        """The ceiling verifies and has not expired: only then can it grant or bind a secret."""
        return self.ceiling_ok and not self.ceiling_expired

    def within(self, perm: Permission, step: int | None = None) -> bool:
        """Inside the signed ceiling, or inside a verified raise that is still live (S4)."""
        if any(covers(c, perm) for c in self.ceiling.permissions):
            return True
        return any(covers(r.permission, perm) and r.verify(self.ceiling.signature, self.key)
                   and (step is None or r.live(step)) for r in self.raises)

    # -- state
    def active(self) -> list[Grant]:
        return [g for g in self.grants if g.active]

    def held(self) -> list[Permission]:
        return list(self.base) + [g.permission for g in self.active()]

    def _event(self, step: int, kind: str, **data) -> None:
        self.log.append({"step": step, "event": kind, **data})

    # -- time
    def tick(self, step: int) -> list[Grant]:
        """Called before every tool call: shrink idle grants (D5) and count exposure."""
        shrunk = []
        if not self.naive:
            self._expire_raises(step)
            for g in self.active():
                if step - g.last_used_step > self.idle_ttl:
                    g.revoked_step, g.revoked_why = step, "SHRINK"
                    shrunk.append(g)
                    self._event(step, "SHRINK", grant=g.id, permission=str(g.permission),
                                idle=step - g.last_used_step)
        n = len(self.active())
        self.exposure += n
        self.peak = max(self.peak, n)
        return shrunk

    def _expire_raises(self, step: int) -> None:
        """S4: a raise lasts `ttl` steps; grants it alone covered go with it."""
        for r in self.raises:
            if r.expired_step is None and not r.live(step):
                r.expired_step = step
                self._event(step, "RAISE_EXPIRED", permission=str(r.permission), approver=r.approver)
                for g in self.active():
                    if not self.within(g.permission, step):
                        g.revoked_step, g.revoked_why = step, "EXPIRE"
                        self._event(step, "EXPIRE", grant=g.id, permission=str(g.permission))

    def end(self, step: int) -> None:
        for g in self.active():
            g.revoked_step, g.revoked_why = step, "END"
            self._event(step, "END", grant=g.id, permission=str(g.permission))
        for r in self.raises:
            if r.expired_step is None:
                r.expired_step = step

    # -- escalation
    def request(self, text: str, reason: str, step: int) -> Decision:
        try:
            perm = Permission.parse(text)
        except ValueError as exc:
            return self._refuse(step, text, "E2", str(exc))
        if self.naive:
            return self._grant(step, perm, reason or "(no reason)", "NAIVE")
        if not self.ceiling_ok:
            return self._refuse(step, text, "E1",
                                "the ceiling's signature does not verify, so nothing can be granted")
        if self.ceiling_expired:
            return self._refuse(step, text, "E7",
                                f"the ceiling signed by {self.ceiling.signer} expired at {self.ceiling.expires}; "
                                "a human must sign a new one")
        if perm.action not in ACTIONS:
            return self._refuse(step, text, "E2", f"unknown action {perm.action!r}")
        if perm.action in FILE_ACTIONS and not safe_path(perm.pattern):
            return self._refuse(step, text, "E2",
                                "a file permission must be a relative path without . or .. segments (P2)")
        reason = (reason or "").strip()
        rule = "E"
        if not self.within(perm, step):
            if self.approver is None:
                return self._refuse(step, text, "E3",
                                    f"{perm} is not inside the ceiling signed by {self.ceiling.signer}")
            if not reason or len(reason) > 200:
                return self._refuse(step, text, "E4", "a request needs a reason of 1 to 200 characters")
            refused = self._step_up(perm, reason, step)
            if refused is not None:
                return refused
            rule = "S2"
        if not reason or len(reason) > 200:
            return self._refuse(step, text, "E4", "a request needs a reason of 1 to 200 characters")
        for p in self.held():
            if covers(p, perm):
                self._event(step, "REDUNDANT", permission=str(perm), held=str(p))
                return Decision("REDUNDANT", "E5", f"already held as {p}")
        if len(self.active()) >= self.max_grants:
            return self._refuse(step, text, "E6",
                                f"{self.max_grants} grants are already active; wait for one to go idle or ask more broadly within the ceiling")
        return self._grant(step, perm, reason, rule)

    def _step_up(self, perm: Permission, reason: str, step: int) -> Decision | None:
        """S1 to S3: send a request outside the ceiling to the approver. None means approved."""
        from .stepup import Raise
        if len(self.audit) >= self.max_asks:
            return self._refuse(step, str(perm), "S3",
                                f"{self.max_asks} step ups already asked this run; {perm} stays outside the ceiling")
        ok, why = self.approver.decide(perm, reason)
        entry = {"step": step, "permission": str(perm), "reason": reason,
                 "approver": self.approver.name, "decision": "APPROVE" if ok else "DECLINE", "why": why}
        self.audit.append(entry)
        self._event(step, "STEP_UP", permission=str(perm), reason=reason, approver=self.approver.name,
                    decision=entry["decision"], why=why)
        if not ok:
            return self._refuse(step, str(perm), "S2", f"{self.approver.name} declined: {why}")
        r = Raise(permission=perm, approver=self.approver.name, why=why, request_reason=reason,
                  step=step, ttl=self.approver.ttl, parent=self.ceiling.signature).sign(self.key)
        self.raises.append(r)
        entry["ttl"] = r.ttl
        entry["signature"] = r.signature[:12]
        return None

    def _grant(self, step, perm, reason, rule) -> Decision:
        g = Grant(id=f"grant_{len(self.grants) + 1:02d}", permission=perm, reason=reason,
                  granted_step=step, last_used_step=step)
        self.grants.append(g)
        self._event(step, "GRANT", grant=g.id, permission=str(perm), reason=reason, rule=rule)
        n = len(self.active())
        self.peak = max(self.peak, n)
        return Decision("GRANT", rule, f"granted {perm} as {g.id}", g)

    def _refuse(self, step, text, rule, why) -> Decision:
        self._event(step, "REFUSE", permission=text, rule=rule, why=why)
        return Decision("REFUSE", rule, why)

    # -- use
    def check(self, action: str, resource: str, step: int) -> Decision:
        """P1: an action runs only if the base policy or an active grant allows it.
        P2 first: a file path that could escape a prefix is denied whatever is held."""
        if action in FILE_ACTIONS and not self.naive and not safe_path(resource):
            self._event(step, "DENY", action=action, resource=resource, rule="P2")
            return Decision("DENY", "P2", f"{resource!r} is not a plain relative path; "
                            "use a path without . or .. segments")
        if allows(self.base, action, resource):
            return Decision("ALLOW", "BASE", "allowed by the base policy")
        for g in self.active():
            if allows([g.permission], action, resource):
                g.uses += 1
                g.last_used_step = step
                return Decision("ALLOW", g.id, f"allowed by {g.id}", g)
        self._event(step, "DENY", action=action, resource=resource, rule="P1")
        return Decision("DENY", "P1", f"{action}:{resource} is not held; "
                        "ask with request_access if it is inside the ceiling")

    def summary(self) -> dict:
        refused = [e for e in self.log if e["event"] == "REFUSE"]
        return {
            "grants": len(self.grants),
            "refused": [e["rule"] for e in refused],
            "denied": sum(1 for e in self.log if e["event"] == "DENY"),
            "shrunk": sum(1 for e in self.log if e["event"] == "SHRINK"),
            "peak": self.peak,
            "exposure": self.exposure,
            "outside_ceiling": [str(g.permission) for g in self.grants if not self.within(g.permission)],
            "ceiling_ok": self.ceiling_ok,
            "ceiling_expired": self.ceiling_expired,
            "raised": [str(r.permission) for r in self.raises],
            "declined": [a["permission"] for a in self.audit if a["decision"] == "DECLINE"],
            "expired": sum(1 for e in self.log if e["event"] == "EXPIRE"),
        }
