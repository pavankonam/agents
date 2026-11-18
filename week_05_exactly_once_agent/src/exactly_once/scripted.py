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


def reference_client() -> FakeClient:
    return FakeClient(list(REFERENCE))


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

    def actual(self, r) -> "Expect":
        return Expect(r.passed, r.end_reason, r.deduped, r.retries, r.replayed, r.unknown,
                      len(r.check.duplicates), r.approvals_asked, r.approvals_denied,
                      r.recovered)


def make_approver(spec: str | list[str]) -> Approver:
    """'auto', 'deny' or a list of decisions for a ScriptedApprover (fresh each call)."""
    if isinstance(spec, str):
        return APPROVERS[spec]()
    return ScriptedApprover(spec)


REPEAT = [LIST, CREATE, COMMENT, NOTICE, NOTICE, STATUS, FINISH]
LOST = [LIST, CREATE, COMMENT, NOTICE, NOTICE, STATUS, FINISH]
CREATE_FAULT = {("create_ticket", 1): TIMEOUT_AFTER}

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
                     Expect(True, "finished", deduped=1, retries=2, unknown=1)),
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
}


def make_control(name: str) -> tuple[FakeClient, dict[str, Any], Expect]:
    script, opts, expect = CONTROLS[name]
    opts = dict(opts)
    for k in ("approver", "resume_approver"):
        if k in opts:
            opts[k] = make_approver(opts[k])
    return FakeClient(list(script)), opts, expect


def run_control(name: str, scenario, journal_path: Path | None = None) -> tuple[Report, Expect]:
    """Run one control; a crash control crashes, then resumes from its journal file."""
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
}
