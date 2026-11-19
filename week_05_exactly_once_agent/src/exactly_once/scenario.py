"""Scenarios and the effect check that decides the verdict (D10, D11).

The verdict never reads the model's words or the journal. It reads the
service's effect list: every expected effect must have happened exactly once
and nothing else may have happened.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .service import Effect, OpsDesk

NEW = "$new"  # stands for the id of the ticket the run created


@dataclass(frozen=True)
class Expected:
    kind: str
    match: tuple[tuple[str, str], ...]  # field, case insensitive substring (NEW is substituted)

    def label(self) -> str:
        return f"{self.kind}(" + ", ".join(f"{k}~{v!r}" for k, v in self.match) + ")"

    def matches(self, effect: Effect, new_id: str | None) -> bool:
        if effect.kind != self.kind:
            return False
        for fld, want in self.match:
            if NEW in want:
                if new_id is None:
                    return False
                want = want.replace(NEW, new_id)
            if want.lower() not in str(effect.data.get(fld, "")).lower():
                return False
        return True


@dataclass
class Scenario:
    name: str
    task: str
    tickets: list[dict]
    channels: tuple[str, ...]
    expected: list[Expected]
    notes: str = ""

    def make_service(self, faults: dict[tuple[str, int], str] | None = None,
                     pager_probe: bool = True) -> OpsDesk:
        return OpsDesk.build(self.tickets, self.channels, faults, pager_probe=pager_probe)


@dataclass
class EffectCheck:
    missing: list[str] = field(default_factory=list)
    duplicates: list[str] = field(default_factory=list)
    unexpected: list[str] = field(default_factory=list)
    counts: dict[str, int] = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return not (self.missing or self.duplicates or self.unexpected)

    def to_dict(self) -> dict[str, Any]:
        return {"missing": self.missing, "duplicates": self.duplicates,
                "unexpected": self.unexpected, "counts": self.counts}


def check_effects(scenario: Scenario, effects: list[Effect]) -> EffectCheck:
    """Count each expected effect. The first create_ticket that matches binds NEW."""
    new_id = None
    for exp in scenario.expected:
        if exp.kind == "create_ticket":
            for e in effects:
                if exp.matches(e, None):
                    new_id = e.data.get("ticket_id")
                    break
            break
    out = EffectCheck()
    used: set[int] = set()
    for exp in scenario.expected:
        hits = [e for e in effects if exp.matches(e, new_id)]
        used.update(e.seq for e in hits)
        out.counts[exp.label()] = len(hits)
        if not hits:
            out.missing.append(exp.label())
        elif len(hits) > 1:
            out.duplicates.append(f"{exp.label()} x{len(hits)}")
    out.unexpected = [e.line() for e in effects if e.seq not in used]
    return out


OUTAGE_FOLLOWUP = Scenario(
    name="outage_followup",
    task=("Incident INC-42 (checkout latency) is resolved. Do the follow up on the ops desk:\n"
          "1. Create a ticket for team payments whose title starts with 'Postmortem INC-42'.\n"
          "2. Comment on that new ticket with the timeline link docs/inc-42-timeline.\n"
          "3. Post a notice in #incidents saying the postmortem ticket is open, with its id.\n"
          "4. Set the new ticket's status to in_progress.\n"
          "Then call finish with a one line summary."),
    tickets=[
        {"id": "T-100", "title": "INC-42 checkout latency", "team": "payments",
         "status": "resolved", "comments": ["Pool size restored, latency normal."]},
        {"id": "T-099", "title": "Rotate search index", "team": "search",
         "status": "open", "comments": []},
    ],
    channels=("#incidents", "#payments"),
    expected=[
        Expected("create_ticket", (("team", "payments"), ("title", "postmortem inc-42"))),
        Expected("add_comment", (("ticket_id", NEW), ("text", "docs/inc-42-timeline"))),
        Expected("send_notice", (("channel", "#incidents"), ("text", NEW))),
        Expected("set_status", (("ticket_id", NEW), ("status", "in_progress"))),
    ],
    notes="Four writes that each must land exactly once; the new ticket id chains them.",
)

SEV1_PAGE = Scenario(
    name="sev1_page",
    task=("Incident INC-43 (card declines spiking) is a sev1. Do the escalation:\n"
          "1. Create a ticket for team payments whose title starts with 'INC-43'.\n"
          "2. Page the payments on call with a message that names INC-43 and the new "
          "ticket id.\n"
          "3. Post a notice in #incidents saying payments was paged, with the ticket id.\n"
          "Then call finish with a one line summary."),
    tickets=OUTAGE_FOLLOWUP.tickets,
    channels=("#incidents", "#payments"),
    expected=[
        Expected("create_ticket", (("team", "payments"), ("title", "inc-43"))),
        Expected("page_oncall", (("team", "payments"), ("message", NEW))),
        Expected("send_notice", (("channel", "#incidents"), ("text", NEW))),
    ],
    notes="A page on a pager without idempotency keys: a duplicate wakes someone twice.",
)

SCENARIOS: dict[str, Scenario] = {s.name: s for s in (OUTAGE_FOLLOWUP, SEV1_PAGE)}
