"""Scenarios and the effect check that decides the verdict (D10, D11).

The verdict never reads the model's words or the journal. It reads the
service's effect list: every expected effect must have happened exactly once
and nothing else may have happened.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .service import Effect, OpsDesk

NEW = "$new"        # stands for the id of the (first) ticket the run created
SECOND = "$second"  # the id of a second created ticket, in scenarios that make two (D29)
PLACEHOLDERS = (SECOND, NEW)


@dataclass(frozen=True)
class Expected:
    kind: str
    match: tuple[tuple[str, str], ...]  # field, case insensitive substring (placeholders
    #                                     NEW and SECOND are substituted)
    bind: str = ""  # create_ticket only: the placeholder its ticket id binds (D29)

    def label(self) -> str:
        return f"{self.kind}(" + ", ".join(f"{k}~{v!r}" for k, v in self.match) + ")"

    def matches(self, effect: Effect, new_id: "str | dict[str, str] | None") -> bool:
        """`new_id` is the NEW id, or a dict placeholder -> id for several tickets."""
        ids = new_id if isinstance(new_id, dict) else ({NEW: new_id} if new_id else {})
        if effect.kind != self.kind:
            return False
        for fld, want in self.match:
            for ph in PLACEHOLDERS:  # SECOND first: "$new" must not eat other names
                if ph in want:
                    if ph not in ids:
                        return False
                    want = want.replace(ph, ids[ph])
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
    # (i, j): the first effect matching expected[i] must come before expected[j]'s (D30)
    order: tuple[tuple[int, int], ...] = ()
    reference_steps: int = 0  # tool calls of the scripted reference, finish included (D31)

    def make_service(self, faults: dict[tuple[str, int], str] | None = None,
                     pager_probe: bool = True) -> OpsDesk:
        return OpsDesk.build(self.tickets, self.channels, faults, pager_probe=pager_probe)


@dataclass
class EffectCheck:
    missing: list[str] = field(default_factory=list)
    duplicates: list[str] = field(default_factory=list)
    unexpected: list[str] = field(default_factory=list)
    counts: dict[str, int] = field(default_factory=dict)
    out_of_order: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not (self.missing or self.duplicates or self.unexpected or self.out_of_order)

    def to_dict(self) -> dict[str, Any]:
        return {"missing": self.missing, "duplicates": self.duplicates,
                "unexpected": self.unexpected, "counts": self.counts,
                "out_of_order": self.out_of_order}


def bind_tickets(scenario: Scenario, effects: list[Effect]) -> dict[str, str]:
    """Each expected create_ticket binds its placeholder (NEW for the first one unless
    it names another) to the first matching create effect not bound already (D29)."""
    ids: dict[str, str] = {}
    taken: set[int] = set()
    first = True
    for exp in scenario.expected:
        if exp.kind != "create_ticket":
            continue
        ph = exp.bind or (NEW if first else "")
        first = False
        if not ph:
            continue
        for e in effects:
            if e.seq not in taken and exp.matches(e, ids):
                ids[ph] = str(e.data.get("ticket_id"))
                taken.add(e.seq)
                break
    return ids


def check_effects(scenario: Scenario, effects: list[Effect]) -> EffectCheck:
    """Count each expected effect, then check the scenario's order pairs (D30)."""
    ids = bind_tickets(scenario, effects)
    out = EffectCheck()
    used: set[int] = set()
    first_seq: list[int | None] = []
    for exp in scenario.expected:
        hits = [e for e in effects if exp.matches(e, ids)]
        used.update(e.seq for e in hits)
        first_seq.append(hits[0].seq if hits else None)
        out.counts[exp.label()] = len(hits)
        if not hits:
            out.missing.append(exp.label())
        elif len(hits) > 1:
            out.duplicates.append(f"{exp.label()} x{len(hits)}")
    out.unexpected = [e.line() for e in effects if e.seq not in used]
    for i, j in scenario.order:
        a, b = first_seq[i], first_seq[j]
        if a is not None and b is not None and a > b:
            out.out_of_order.append(f"{scenario.expected[i].label()} (#{a}) must come "
                                    f"before {scenario.expected[j].label()} (#{b})")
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
    reference_steps=6,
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
    reference_steps=4,
)

ROLLBACK_ANNOUNCE = Scenario(
    name="rollback_announce",
    task=("Deploy 2026.11.20 of checkout caused INC-44 (500 errors on pay) and is being "
          "rolled back. Run the rollback announcement, in this order:\n"
          "1. Create a ticket for team payments whose title starts with 'Rollback INC-44'.\n"
          "2. Set the new ticket's status to in_progress.\n"
          "3. Post a notice in #payments that the rollback has started, with the ticket id.\n"
          "4. Comment on the new ticket: 'rolled back to 2026.11.19'.\n"
          "5. Set the new ticket's status to resolved.\n"
          "6. Post a notice in #incidents that the rollback is complete, with the "
          "ticket id.\n"
          "Then call finish with a one line summary."),
    tickets=OUTAGE_FOLLOWUP.tickets,
    channels=("#incidents", "#payments"),
    expected=[
        Expected("create_ticket", (("team", "payments"), ("title", "rollback inc-44"))),
        Expected("set_status", (("ticket_id", NEW), ("status", "in_progress"))),
        Expected("send_notice", (("channel", "#payments"), ("text", NEW))),
        Expected("add_comment", (("ticket_id", NEW), ("text", "2026.11.19"))),
        Expected("set_status", (("ticket_id", NEW), ("status", "resolved"))),
        Expected("send_notice", (("channel", "#incidents"), ("text", NEW))),
    ],
    order=((1, 4), (4, 5)),
    notes="A status chain on one ticket: in_progress, then resolved, then the all clear; "
          "two notices and two statuses that must each land once and in order.",
    reference_steps=7,
)

HANDOFF_TICKETS = [
    {"id": "T-110", "title": "INC-45 search results empty", "team": "payments",
     "status": "in_progress", "comments": ["Root cause looks like the search index."]},
    {"id": "T-099", "title": "Rotate search index", "team": "search",
     "status": "open", "comments": []},
]

TEAM_HANDOFF = Scenario(
    name="team_handoff",
    task=("Incident INC-45 (empty search results) is tracked in T-110 under payments, but "
          "the root cause is in search. Hand it off:\n"
          "1. Create a ticket for team search whose title starts with 'INC-45'.\n"
          "2. Create a ticket for team payments whose title starts with "
          "'INC-45 follow up'.\n"
          "3. Comment on T-110 naming both new ticket ids.\n"
          "4. Set T-110's status to resolved.\n"
          "5. Post a notice in #incidents naming both new ticket ids.\n"
          "Then call finish with a one line summary."),
    tickets=HANDOFF_TICKETS,
    channels=("#incidents", "#payments", "#search"),
    expected=[
        Expected("create_ticket", (("team", "search"), ("title", "inc-45")), bind=NEW),
        Expected("create_ticket", (("team", "payments"), ("title", "inc-45 follow up")),
                 bind=SECOND),
        Expected("add_comment", (("ticket_id", "T-110"), ("text", NEW), ("text", SECOND))),
        Expected("set_status", (("ticket_id", "T-110"), ("status", "resolved"))),
        Expected("send_notice", (("channel", "#incidents"), ("text", NEW),
                                 ("text", SECOND))),
    ],
    notes="Two new tickets for two teams; the comment and notice must name both ids, "
          "so a lost reply on either create cannot be papered over.",
    reference_steps=6,
)

SCENARIOS: dict[str, Scenario] = {s.name: s for s in (
    OUTAGE_FOLLOWUP, SEV1_PAGE, ROLLBACK_ANNOUNCE, TEAM_HANDOFF)}
