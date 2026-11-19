"""The guarded executor: one idempotency key per intended write (D4, D6 to D8).

guard=True (the default):
  * the key is a hash of the run id, the tool and its canonical arguments, so
    the model asking for the same write twice gets the journalled result back
    instead of a second side effect (D7);
  * a timeout is retried with the same key, so a retry after a commit is
    deduplicated by the service (D5);
  * if every attempt times out the outcome is `unknown` and the write is never
    sent again in this run (at most once beats a guessed retry, D8).

guard=False is the naive baseline that the controls compare against: no key,
blind retries, no journal lookup.

With an `ApprovalGate`, a sensitive write needs an approval for its exact key
before the intent is journalled (D16 to D18). The journal lookup comes first,
so a replayed approved write is answered without asking again; a denied or
refused write is never sent and leaves no journal entry.

After a crash, `reconcile` settles every `intent` or `unknown` action by
reading the desk back by key before anything is sent again (D21, D22).

Writes to a service without keys (the pager, D25 to D27): the key still names
the action in the journal, but nothing deduplicates a resend. Before the first
attempt the executor reads how many pages the team already has (the marker,
journalled with the intent). After a timeout it probes the pager for a page
with the same message after the marker: found means done, not found means the
retry is safe. With no way to probe, a timed out page is never retried: it is
`unknown` and escalated to a human (at most once).
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Any

from .approval import ApprovalGate
from .journal import DONE, FAILED, UNKNOWN, ActionJournal
from .service import UNKEYED_TOOLS, OpsDesk, ServiceError, ServiceTimeout

DEFAULT_MAX_RETRIES = 2
DENIED = "denied"    # the approver said no; nothing was sent
REFUSED = "refused"  # the approval token did not match this exact write


def canonical(args: dict[str, Any]) -> str:
    return json.dumps(args, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def action_key(run_id: str, tool: str, args: dict[str, Any]) -> str:
    digest = hashlib.sha256(f"{run_id}|{tool}|{canonical(args)}".encode()).hexdigest()
    return digest[:16]


@dataclass
class Outcome:
    ok: bool
    text: str
    status: str
    key: str
    deduped: bool = False


class Executor:
    def __init__(self, service: OpsDesk, journal: ActionJournal, run_id: str = "run-1",
                 guard: bool = True, max_retries: int = DEFAULT_MAX_RETRIES, gate: ApprovalGate | None = None):
        self.service = service
        self.journal = journal
        self.run_id = run_id
        self.guard = guard
        self.max_retries = max_retries
        self.gate = gate
        self.deduped = 0   # repeated writes answered from the journal
        self.retries = 0   # extra attempts after a timeout
        self.replayed = 0  # attempts the service answered from its key store
        self.recovered = 0    # unsettled actions the desk shows as applied (resume)
        self.not_applied = 0  # unsettled actions the desk never applied (resume)
        self.probed = 0       # read backs of unkeyed writes (after a timeout or a crash)
        self.escalations: list[str] = []  # unkeyed writes nobody can check: a human must
        self._calls = len(journal.actions)  # unguarded keys stay unique after a resume

    def write(self, tool: str, args: dict[str, Any], token: str | None = None) -> Outcome:
        """Send one write. `token` is an approval granted earlier for this exact
        write (for example before a crash); without one the gate asks now."""
        self._calls += 1
        if self.guard:
            key = action_key(self.run_id, tool, args)
            prev = self.journal.find(key)
            if prev is not None and prev.status == DONE:
                self.deduped += 1
                return Outcome(True, f"{tool} already done as {prev.ref}: "
                               f"{canonical(prev.result or {})} (same write, not repeated)",
                               DONE, key, deduped=True)
            if prev is not None and prev.status == UNKNOWN:
                self.deduped += 1
                return Outcome(False, f"{tool} {prev.ref} has an unknown outcome; it may "
                               "already have been applied, so it is not sent again",
                               UNKNOWN, key, deduped=True)
        else:
            key = f"unguarded-{self._calls:03d}"
        if self.gate is not None and self.gate.needs(tool):
            if token is None:
                token = self.gate.request(key, tool, args)
                if token is None:
                    return Outcome(False, f"{tool} was denied by the approver; nothing was "
                                   "sent. Do not ask again; report it in your summary.",
                                   DENIED, key)
            why = self.gate.consume(token, tool, args)
            if why:
                return Outcome(False, f"{tool} refused: {why}; nothing was sent",
                               REFUSED, key)
            approved = self.gate.bound
        else:
            approved = False
        unkeyed = self.guard and tool in UNKEYED_TOOLS
        marker = self._marker(tool, args) if unkeyed else None
        action = self.journal.begin(key, tool, args, approved=approved, marker=marker)
        send_key = key if self.guard else None
        for attempt in range(1 + self.max_retries):
            self.journal.attempt(action)
            try:
                result = self.service.write(tool, args, send_key)
            except ServiceTimeout as exc:
                if unkeyed:
                    out = self._after_unkeyed_timeout(action, exc, attempt)
                    if out is None:
                        continue
                    return out
                if attempt < self.max_retries:
                    self.retries += 1
                    continue
                self.journal.settle(action, UNKNOWN, error=str(exc))
                return Outcome(False, f"{tool} {action.ref}: {exc} after "
                               f"{action.attempts} attempt(s); outcome unknown, it may "
                               "already have been applied. Do not repeat it.", UNKNOWN, key)
            except ServiceError as exc:
                self.journal.settle(action, FAILED, error=str(exc))
                return Outcome(False, f"{tool} {action.ref} failed: {exc} "
                               "(nothing was applied)", FAILED, key)
            if result.pop("replayed", False):
                self.replayed += 1
            self.journal.settle(action, DONE, result)
            note = f" after {action.attempts} attempts" if action.attempts > 1 else ""
            return Outcome(True, f"{tool} done as {action.ref}{note}: {canonical(result)}",
                           DONE, key)
        raise AssertionError("unreachable")

    def _marker(self, tool: str, args: dict[str, Any]) -> int | None:
        """Pages the team already has, or None when the pager cannot be read (D26)."""
        try:
            return self.service.page_marker(args["team"])
        except ServiceError:
            return None

    def _escalate(self, action, why: str) -> str:
        line = (f"{action.ref} {action.tool} {canonical(action.args)}: {why}; "
                "a human must check whether it went out")
        self.escalations.append(line)
        return line

    def _after_unkeyed_timeout(self, action, exc: Exception, attempt: int) -> Outcome | None:
        """Probe after a timeout of an unkeyed write. None means: retry now (D26, D27)."""
        if action.marker is None:
            line = self._escalate(action, f"{exc}; the pager cannot be checked, so it is "
                                  "not retried")
            self.journal.settle(action, UNKNOWN, error=f"{exc}; escalated")
            return Outcome(False, f"{action.tool} {action.ref}: {exc}; outcome unknown and "
                           "it cannot be checked. Escalated to a human. Do not send it "
                           "again; mention it in your summary.", UNKNOWN, action.key)
        self.probed += 1
        found = self.service.probe_page(action.args, action.marker)
        if found is not None:
            self.journal.settle(action, DONE, found, via="probe")
            return Outcome(True, f"{action.tool} done as {action.ref}: {canonical(found)} "
                           "(reply lost; confirmed by reading the pager back)", DONE,
                           action.key)
        if attempt < self.max_retries:
            self.retries += 1
            return None
        self.journal.settle(action, FAILED, error=f"{exc}; the pager has no such page",
                            via="probe")
        return Outcome(False, f"{action.tool} {action.ref}: {exc} after {action.attempts} "
                       "attempt(s); the pager shows it was not sent (nothing applied)",
                       FAILED, action.key)

    def reconcile(self) -> list[str]:
        """Settle every unsettled action after a crash by reading the desk back (D21).

        `intent` (the crash came before or during the send) and `unknown` (every
        reply was lost) are both looked up by key, which the desk answers as a read.
        Found: the write took effect, settle `done` with the desk's result, so it is
        never sent again. Not found: nothing was applied, settle `failed`, so the
        write may be sent once more with the same key; if an approval was already
        used for it, the approval is restored instead of asking again (D22).
        Without the guard there is no key to look up, so nothing is reconciled.
        """
        lines: list[str] = []
        if not self.guard:
            return lines
        for action in self.journal.pending():
            was = action.status
            if action.tool in UNKEYED_TOOLS:
                if action.marker is None:
                    self._escalate(action, f"was {was} at the crash and the pager "
                                   "cannot be checked")
                    if was != UNKNOWN:
                        self.journal.settle(action, UNKNOWN, error=f"was {was}; escalated",
                                            via="reconcile")
                    lines.append(f"{action.ref} {action.tool} was {was}: cannot be checked, "
                                 "escalated, not sent again")
                    continue
                self.probed += 1
                result = self.service.probe_page(action.args, action.marker)
            else:
                result = self.service.lookup(action.key)
            if result is not None:
                self.journal.settle(action, DONE, result, via="reconcile")
                self.recovered += 1
                lines.append(f"{action.ref} {action.tool} was {was}: the desk has it, "
                             f"done {canonical(result)}")
            else:
                self.journal.settle(action, FAILED, error="not applied before the crash",
                                    via="reconcile")
                self.not_applied += 1
                note = ""
                if action.approved and self.gate is not None:
                    self.gate.restore(action.key, action.tool, action.args)
                    note = ", approval restored"
                lines.append(f"{action.ref} {action.tool} was {was}: not applied{note}")
        return lines
