"""Approvals bound to one exact action (D16 to D19).

A sensitive write needs an approval before it is sent. The approval token is
the write's action key (run id, tool and canonical arguments), so it covers
exactly that write and nothing else:

  * a denied write is not put to the approver again in the same run;
  * a token is consumed once; using it again is refused;
  * a token presented with arguments that differ from what was approved is
    refused ("arguments changed after approval"), and nothing is sent;
  * a continuation that replays an approved write that already happened is
    answered from the journal before the gate is reached, so the approver is
    not asked again and nothing is sent twice (the executor does this, D17).

The approver is a policy object (auto, deny, scripted) so tests and controls
stay deterministic. `bound=False` is the naive gate for the unguarded
baseline: once a tool was approved in a run, later calls to it pass without
asking, which is how an approved write can run twice.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Iterable

SENSITIVE_TOOLS = ("send_notice", "set_status")

APPROVE = "approve"
DENY = "deny"


def _canonical(args: dict[str, Any]) -> str:
    return json.dumps(args, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


class Approver:
    """Decides one request. Returns APPROVE or DENY."""

    name = "base"

    def decide(self, tool: str, args: dict[str, Any]) -> str:  # pragma: no cover
        raise NotImplementedError


class AutoApprover(Approver):
    name = "auto"

    def decide(self, tool: str, args: dict[str, Any]) -> str:
        return APPROVE


class DenyApprover(Approver):
    name = "deny"

    def decide(self, tool: str, args: dict[str, Any]) -> str:
        return DENY


class ScriptedApprover(Approver):
    """Answers requests in order from a list; denies once the list runs out."""

    name = "scripted"

    def __init__(self, decisions: Iterable[str]):
        self.decisions = list(decisions)
        for d in self.decisions:
            if d not in (APPROVE, DENY):
                raise ValueError(f"decision must be {APPROVE!r} or {DENY!r}, not {d!r}")

    def decide(self, tool: str, args: dict[str, Any]) -> str:
        return self.decisions.pop(0) if self.decisions else DENY


APPROVERS = {"auto": AutoApprover, "deny": DenyApprover}


@dataclass
class Approval:
    token: str
    tool: str
    args: str  # canonical JSON of the approved arguments
    consumed: bool = False


@dataclass
class ApprovalGate:
    approver: Approver
    sensitive: tuple[str, ...] = SENSITIVE_TOOLS
    bound: bool = True
    grants: dict[str, Approval] = field(default_factory=dict)
    approved_tools: set[str] = field(default_factory=set)  # naive gate only
    denied_tokens: set[str] = field(default_factory=set)
    log: list[str] = field(default_factory=list)
    asked: int = 0
    denied: int = 0
    refused: int = 0

    def needs(self, tool: str) -> bool:
        return tool in self.sensitive

    def request(self, token: str, tool: str, args: dict[str, Any]) -> str | None:
        """Ask the approver about this exact write. Returns the token, or None if denied."""
        if not self.bound and tool in self.approved_tools:
            self.log.append(f"{tool} {token}: passed, {tool} was approved earlier in the run")
            return token
        grant = self.grants.get(token)
        if self.bound and grant is not None and not grant.consumed:
            self.log.append(f"{tool} {token}: approved before the crash, not asked again")
            return token
        if token in self.denied_tokens:
            self.log.append(f"{tool} {token}: denied earlier, not asked again")
            return None
        self.asked += 1
        decision = self.approver.decide(tool, dict(args))
        if decision != APPROVE:
            self.denied += 1
            self.denied_tokens.add(token)
            self.log.append(f"{tool} {token}: denied by {self.approver.name}")
            return None
        self.grants[token] = Approval(token, tool, _canonical(args))
        self.approved_tools.add(tool)
        self.log.append(f"{tool} {token}: approved by {self.approver.name}")
        return token

    def restore(self, token: str, tool: str, args: dict[str, Any]) -> None:
        """Re-grant an approval the journal shows was used for a write that never
        reached the desk (the crash came between the approval and the send, D22)."""
        self.grants[token] = Approval(token, tool, _canonical(args))
        self.approved_tools.add(tool)
        self.log.append(f"{tool} {token}: approval restored from the journal")

    def consume(self, token: str, tool: str, args: dict[str, Any]) -> str:
        """Use an approval for this write. Returns '' when allowed, else the reason."""
        if not self.bound:
            return ""
        grant = self.grants.get(token)
        why = ""
        if grant is None:
            why = "no approval with this token"
        elif grant.consumed:
            why = "approval already used"
        elif grant.tool != tool:
            why = f"approval is for {grant.tool}, not {tool}"
        elif grant.args != _canonical(args):
            why = "arguments changed after approval"
        if why:
            self.refused += 1
            self.log.append(f"{tool} {token}: refused, {why}")
            return why
        grant.consumed = True
        self.log.append(f"{tool} {token}: approval used")
        return ""
