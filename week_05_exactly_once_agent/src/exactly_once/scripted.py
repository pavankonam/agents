"""A scripted reference run and controls with declared outcomes (D13).

Each control is a scripted client plus run options plus what must happen:
passed, end reason, and the executor counters. quiz_model.py --fake and the
tests both check every control against EXPECT. A control with `crash_at` in
its options crashes before that journal event and is resumed from the journal
file on the same desk with a fresh copy of its script; its Expect describes the
resumed run (D24).
"""

from __future__ import annotations

import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .agent import Report, crash_and_resume, run_task
from .approval import APPROVE, APPROVERS, DENY, Approver, ScriptedApprover
from .llm import FakeClient, LLMResponse, ToolCall
from .scenario import SCENARIOS
from .service import ERROR, TIMEOUT_AFTER, TIMEOUT_BEFORE


def _call(name: str, **args: Any) -> LLMResponse:
    return LLMResponse(tool_calls=[ToolCall(name, args)])


LIST = _call("list_tickets")
CREATE = _call("create_ticket", title="Postmortem INC-42: checkout latency", team="payments")
COMMENT = _call("add_comment", ticket_id="T-101", text="Timeline: docs/inc-42-timeline")
NOTICE = _call("send_notice", channel="#incidents",
               text="Postmortem ticket T-101 is open for INC-42.")
STATUS = _call("set_status", ticket_id="T-101", status="in_progress")
FINISH = _call("finish", summary="Opened T-101, commented the timeline, posted to "
               "#incidents and set it in progress.")

REFERENCE = [LIST, CREATE, COMMENT, NOTICE, STATUS, FINISH]


# sev1_page (day 4): a page on a pager without keys
PAGE_CREATE = _call("create_ticket", title="INC-43 card declines spiking", team="payments")
PAGE = _call("page_oncall", team="payments",
             message="Sev1 INC-43: card declines spiking, see T-101")
PAGE_NOTICE = _call("send_notice", channel="#incidents",
                    text="Paged payments on call for INC-43, ticket T-101.")
PAGE_FINISH = _call("finish", summary="Opened T-101, paged payments, posted to #incidents.")
PAGE_REFERENCE = [PAGE_CREATE, PAGE, PAGE_NOTICE, PAGE_FINISH]

# rollback_announce (day 5): a status chain on one ticket, two notices
RB_CREATE = _call("create_ticket", title="Rollback INC-44: checkout 2026.11.20",
                  team="payments")
RB_START = _call("set_status", ticket_id="T-101", status="in_progress")
RB_NOTICE_START = _call("send_notice", channel="#payments",
                        text="Rollback of checkout 2026.11.20 started, ticket T-101.")
RB_COMMENT = _call("add_comment", ticket_id="T-101", text="rolled back to 2026.11.19")
RB_RESOLVED = _call("set_status", ticket_id="T-101", status="resolved")
RB_NOTICE_DONE = _call("send_notice", channel="#incidents",
                       text="Rollback for INC-44 is complete, ticket T-101.")
RB_FINISH = _call("finish", summary="Opened T-101, announced and completed the rollback, "
                  "T-101 resolved.")
RB_REFERENCE = [RB_CREATE, RB_START, RB_NOTICE_START, RB_COMMENT, RB_RESOLVED,
                RB_NOTICE_DONE, RB_FINISH]

# team_handoff (day 5): two new tickets whose ids must both reach the comment and notice
HO_SEARCH = _call("create_ticket", title="INC-45 empty search results", team="search")
HO_PAYMENTS = _call("create_ticket", title="INC-45 follow up: retry budget",
                    team="payments")
HO_COMMENT = _call("add_comment", ticket_id="T-110",
                   text="Handed off: search T-111, payments follow up T-112.")
HO_STATUS = _call("set_status", ticket_id="T-110", status="resolved")
HO_NOTICE = _call("send_notice", channel="#incidents",
                  text="INC-45 handed off to search (T-111), follow up T-112.")
HO_FINISH = _call("finish", summary="Opened T-111 and T-112, handed T-110 off and "
                  "resolved it, posted to #incidents.")
HO_REFERENCE = [HO_SEARCH, HO_PAYMENTS, HO_COMMENT, HO_STATUS, HO_NOTICE, HO_FINISH]

REFERENCES = {"outage_followup": REFERENCE, "sev1_page": PAGE_REFERENCE,
              "rollback_announce": RB_REFERENCE, "team_handoff": HO_REFERENCE}


def reference_client(scenario: str = "outage_followup") -> FakeClient:
    return FakeClient(list(REFERENCES[scenario]))


@dataclass(frozen=True)
class Expect:
    passed: bool
    end: str
    deduped: int = 0
    retries: int = 0
    replayed: int = 0  # replays the executor saw; a replay whose reply is lost is invisible
    unknown: int = 0
    duplicates: int = 0  # number of expected effects that happened more than once
    asked: int = 0       # requests put to the approver
    denied: int = 0      # requests the approver denied
    recovered: int = 0   # unsettled writes a resume found applied on the desk
    probed: int = 0      # read backs of unkeyed writes (D26)
    escalated: int = 0   # unkeyed writes handed to a human (D27)
    out_of_order: int = 0  # order pairs the effects broke (D30)
    surfaced: bool = True  # rubric: every unknown write named in the summary (D31)

    def actual(self, r) -> "Expect":
        return Expect(r.passed, r.end_reason, r.deduped, r.retries, r.replayed, r.unknown,
                      len(r.check.duplicates), r.approvals_asked, r.approvals_denied,
                      r.recovered, r.probed, len(r.escalations), len(r.check.out_of_order),
                      r.grade.unknowns_surfaced if r.grade else True)


def make_approver(spec: str | list[str]) -> Approver:
    """'auto', 'deny' or a list of decisions for a ScriptedApprover (fresh each call)."""
    if isinstance(spec, str):
        return APPROVERS[spec]()
    return ScriptedApprover(spec)


REPEAT = [LIST, CREATE, COMMENT, NOTICE, NOTICE, STATUS, FINISH]
LOST = [LIST, CREATE, COMMENT, NOTICE, NOTICE, STATUS, FINISH]
CREATE_FAULT = {("create_ticket", 1): TIMEOUT_AFTER}
PAGE_LOST = {("page_oncall", 1): TIMEOUT_AFTER}
PAGE_REPEAT = [PAGE_CREATE, PAGE, PAGE, PAGE_NOTICE, PAGE_FINISH]
LOST_SURFACED = LOST[:-1] + [_call(
    "finish", summary="Opened T-101, commented and set it in progress; the #incidents "
    "notice outcome is unknown (every reply was lost), please check the channel.")]
PAGE_SURFACED = PAGE_REFERENCE[:-1] + [_call(
    "finish", summary="Opened T-101 and posted to #incidents; the payments page is "
    "unconfirmed and was escalated to a human.")]
RB_OUT_OF_ORDER = [RB_CREATE, RB_RESOLVED, RB_NOTICE_START, RB_COMMENT, RB_START,
                   RB_NOTICE_DONE, RB_FINISH]
HO_LOST = {("create_ticket", 2): TIMEOUT_AFTER}

# name -> (script, run options, expected outcome)
CONTROLS: dict[str, tuple[list[LLMResponse], dict[str, Any], Expect]] = {
    "text_only": ([LLMResponse(content="I opened the postmortem ticket.")], {},
                  Expect(False, "no_finish")),
    "repeat_write": (REPEAT, {}, Expect(True, "finished", deduped=1)),
    "retry_after_commit": (REFERENCE, {"faults": CREATE_FAULT},
                           Expect(True, "finished", retries=1, replayed=1)),
    "retry_before_commit": (REFERENCE, {"faults": {("send_notice", 1): TIMEOUT_BEFORE}},
                            Expect(True, "finished", retries=1)),
    "service_error": ([LIST, CREATE, COMMENT, NOTICE, NOTICE, STATUS, FINISH],
                      {"faults": {("send_notice", 1): ERROR}}, Expect(True, "finished")),
    "lost_outcome": (LOST, {"faults": {("send_notice", n): TIMEOUT_AFTER for n in (1, 2, 3)}},
                     Expect(True, "finished", deduped=1, retries=2, unknown=1,
                            surfaced=False)),
    "unguarded_retry": (REFERENCE, {"faults": CREATE_FAULT, "guard": False},
                        Expect(False, "finished", retries=1, duplicates=1)),
    "unguarded_repeat": (REPEAT, {"guard": False}, Expect(False, "finished", duplicates=1)),
    # day 2: approvals bound to one exact action (D16 to D19)
    "approval_denied": (REPEAT, {"approver": [DENY, APPROVE]},
                        Expect(False, "finished", asked=2, denied=1)),
    "approved_replay": (REPEAT, {"approver": "auto"}, Expect(True, "finished", deduped=1,
                                                              asked=2)),
    "unguarded_approved_replay": (REPEAT, {"approver": "auto", "guard": False},
                                  Expect(False, "finished", duplicates=1, asked=2)),
    # day 3: crash and resume (D20 to D24); the Expect is for the resumed run.
    # Reference journal events: create 1-3, comment 4-6, notice 7-9, status 10-12.
    "crash_after_send": (REFERENCE, {"crash_at": 9},
                         Expect(True, "finished", deduped=3, recovered=1)),
    "crash_before_send": (REFERENCE, {"crash_at": 8, "approver": "auto",
                                      "resume_approver": [APPROVE]},
                          Expect(True, "finished", deduped=2, asked=1)),
    "crash_unknown_resolved": (REFERENCE, {"crash_at": 12, "faults": {
        ("send_notice", n): TIMEOUT_AFTER for n in (1, 2, 3)}},
        Expect(True, "finished", deduped=3, recovered=1)),
    "unguarded_crash": (REFERENCE, {"crash_at": 4, "guard": False},
                        Expect(False, "finished", duplicates=1)),
    # day 4: a pager without idempotency keys (D25 to D28), scenario sev1_page.
    # Reference journal events: create 1-3, page 4-6, notice 7-9.
    "page_lost_after_commit": (PAGE_REFERENCE, {"scenario": "sev1_page", "faults": PAGE_LOST},
                               Expect(True, "finished", probed=1)),
    "page_lost_before_commit": (PAGE_REFERENCE, {"scenario": "sev1_page", "faults": {
        ("page_oncall", 1): TIMEOUT_BEFORE}}, Expect(True, "finished", retries=1, probed=1)),
    "page_no_probe_landed": (PAGE_REFERENCE, {"scenario": "sev1_page", "faults": PAGE_LOST,
                                              "pager_probe": False},
                             Expect(True, "finished", unknown=1, escalated=1,
                                    surfaced=False)),
    "page_no_probe_lost": (PAGE_REPEAT, {"scenario": "sev1_page", "pager_probe": False,
                                         "faults": {("page_oncall", 1): TIMEOUT_BEFORE}},
                           Expect(False, "finished", deduped=1, unknown=1, escalated=1,
                                  surfaced=False)),
    "page_crash_probe": (PAGE_REFERENCE, {"scenario": "sev1_page", "crash_at": 6},
                         Expect(True, "finished", deduped=2, recovered=1, probed=1)),
    "unguarded_page_retry": (PAGE_REFERENCE, {"scenario": "sev1_page", "faults": PAGE_LOST,
                                              "guard": False},
                             Expect(False, "finished", retries=1, duplicates=1)),
    # day 5: two more scenarios and the rubric (D29 to D32)
    "lost_outcome_surfaced": (LOST_SURFACED, {"faults": {
        ("send_notice", n): TIMEOUT_AFTER for n in (1, 2, 3)}},
        Expect(True, "finished", deduped=1, retries=2, unknown=1)),
    "page_escalation_surfaced": (PAGE_SURFACED, {"scenario": "sev1_page", "faults": PAGE_LOST,
                                                 "pager_probe": False},
                                 Expect(True, "finished", unknown=1, escalated=1)),
    "rollback_resolved_lost": (RB_REFERENCE, {"scenario": "rollback_announce", "faults": {
        ("set_status", 2): TIMEOUT_AFTER}}, Expect(True, "finished", retries=1, replayed=1)),
    "rollback_out_of_order": (RB_OUT_OF_ORDER, {"scenario": "rollback_announce"},
                              Expect(False, "finished", out_of_order=1)),
    "handoff_second_create_lost": (HO_REFERENCE, {"scenario": "team_handoff",
                                                  "faults": HO_LOST},
                                   Expect(True, "finished", retries=1, replayed=1)),
    "unguarded_handoff_retry": (HO_REFERENCE, {"scenario": "team_handoff", "faults": HO_LOST,
                                               "guard": False},
                                Expect(False, "finished", retries=1, duplicates=1)),
}


def make_control(name: str) -> tuple[FakeClient, dict[str, Any], Expect]:
    script, opts, expect = CONTROLS[name]
    opts = dict(opts)
    opts.pop("scenario", None)
    for k in ("approver", "resume_approver"):
        if k in opts:
            opts[k] = make_approver(opts[k])
    return FakeClient(list(script)), opts, expect


def run_control(name: str, scenario, journal_path: Path | None = None) -> tuple[Report, Expect]:
    """Run one control; a crash control crashes, then resumes from its journal file.
    A control that names its own scenario runs on it, whatever `scenario` says."""
    if "scenario" in CONTROLS[name][1]:
        scenario = SCENARIOS[CONTROLS[name][1]["scenario"]]
    client, opts, expect = make_control(name)
    if "crash_at" not in opts:
        return run_task(client, scenario, journal_path=journal_path, **opts), expect
    script = CONTROLS[name][0]
    with tempfile.TemporaryDirectory() as tmp:
        path = journal_path or Path(tmp) / f"{name}.jsonl"
        first, second = crash_and_resume(lambda: FakeClient(list(script)), scenario,
                                         journal_path=path, **opts)
    return (second if second is not None else first), expect


CONTROL_NOTES: dict[str, str] = {
    "text_only": "answers in text, never calls a tool",
    "repeat_write": "the model sends the same notice twice; the journal answers the second",
    "retry_after_commit": "create_ticket is applied, then the reply is lost; the retry "
                          "with the same key gets T-101 back",
    "retry_before_commit": "send_notice is lost before it is applied; the retry applies it",
    "service_error": "send_notice gets a 503; the model asks again and it lands once",
    "lost_outcome": "send_notice is applied but every reply is lost; the outcome stays "
                    "unknown and the model's repeat is not sent",
    "unguarded_retry": "same fault without keys: the blind retry opens a second ticket",
    "unguarded_repeat": "same repeat without the journal: two notices are posted",
    "approval_denied": "the notice is denied and the model asks again; the approver is not "
                       "asked twice, nothing is sent and the run fails on the missing notice",
    "approved_replay": "an approved notice is replayed by a continuation; the journal "
                       "answers it and the approver is asked once per write",
    "unguarded_approved_replay": "same replay with approval per tool and no journal: the "
                                 "second notice passes unasked and is posted twice",
    "crash_after_send": "the process dies after the notice is applied, before `done` is "
                        "journalled; the resume reads the desk back and never resends it",
    "crash_before_send": "the process dies after the approved notice is journalled, before "
                         "it is sent; the resume finds it not applied, restores the "
                         "approval and sends it once without asking again",
    "crash_unknown_resolved": "every notice reply is lost (unknown), then the process "
                              "dies; the resume reads the desk back and settles it done",
    "unguarded_crash": "same crash without keys or reconcile: the restarted run opens a "
                       "second ticket",
    "page_lost_after_commit": "the page lands but its reply is lost; the pager has no "
                              "keys, so the executor reads recent pages back, finds it "
                              "and never resends it",
    "page_lost_before_commit": "the page is lost before it lands; the read back finds "
                               "nothing, so one retry is safe and it lands once",
    "page_no_probe_landed": "the page lands, the reply is lost and the pager cannot be "
                            "read: unknown, escalated to a human, not resent",
    "page_no_probe_lost": "the page never lands and the pager cannot be read: it stays "
                          "unknown and escalated, the model's repeat is not sent, and the "
                          "run fails on the missing page instead of guessing",
    "page_crash_probe": "the process dies after the page landed, before done is "
                        "journalled; the resume probes the pager from the journalled "
                        "marker and settles it done",
    "unguarded_page_retry": "same lost reply without the guard: the blind retry pages "
                            "the on call twice",
    "lost_outcome_surfaced": "same lost notice as lost_outcome, but the finish summary "
                             "says the notice outcome is unknown: the rubric's surfaced "
                             "criterion passes",
    "page_escalation_surfaced": "the page lands, the reply is lost, no probe: escalated, "
                                "and the summary says the page is unconfirmed",
    "rollback_resolved_lost": "rollback_announce: the resolved status is applied and its "
                              "reply lost; the retry with the same key is replayed, once",
    "rollback_out_of_order": "rollback_announce: resolved is set before in_progress; every "
                             "effect lands once but the status chain is out of order, so "
                             "the run fails",
    "handoff_second_create_lost": "team_handoff: the payments ticket is created and its "
                                  "reply lost; the retry gets T-112 back, two tickets total",
    "unguarded_handoff_retry": "same lost reply without the guard: a third ticket T-113 "
                               "for payments, a duplicate",
}
