"""A scripted reference run and controls with declared outcomes (D13).

Each control is a scripted client plus run options plus what must happen:
passed, end reason, and the executor counters. quiz_model.py --fake and the
tests both check every control against EXPECT.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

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

    def actual(self, r) -> "Expect":
        return Expect(r.passed, r.end_reason, r.deduped, r.retries, r.replayed, r.unknown,
                      len(r.check.duplicates))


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
}


def make_control(name: str) -> tuple[FakeClient, dict[str, Any], Expect]:
    script, opts, expect = CONTROLS[name]
    return FakeClient(list(script)), dict(opts), expect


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
}
