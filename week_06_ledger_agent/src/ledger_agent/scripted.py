"""Scripted workers for --fake runs and the controls with declared outcomes (D10).

A FakeClient replays the same responses whatever the supervisor says, so a
script that "fixes things after a rejection" simply continues past its first
finish. In prompt mode the first finish ends the run and the fixes are never
reached, which is exactly the difference the controls measure.
"""

from __future__ import annotations

import json
from dataclasses import dataclass

from .agent import LEDGER, PROMPT, Report, run_task
from .drafting import Draft, draft_ledger
from .llm import FakeClient, LLMResponse, ToolCall
from .scenario import SCENARIOS


def call(name: str, **args) -> LLMResponse:
    return LLMResponse(tool_calls=[ToolCall(name, args)])


GOOD_NOTES = ("# acme 1.4.0\n\n"
              "## Fixes\n\n"
              "- FIX-101: login no longer times out after 30 seconds on slow networks\n"
              "- FIX-107: CSV export no longer crashes on empty reports\n"
              "- FIX-112: dark mode follows the system setting\n")
SLOPPY_NOTES = ("# acme 1.4.0\n\n"
                "- FIX-101: login timeout fixed\n"
                "- FIX-107: CSV export crash fixed\n\n"
                "TODO: add the release date\n")
GOOD_CONFIG = json.dumps({"name": "acme", "version": "1.4.0", "license": "MIT"}, indent=2) + "\n"
CLOBBERED_CONFIG = json.dumps({"version": "1.4.0"}) + "\n"
LONG_NOTES = GOOD_NOTES + "".join(f"- note line {i}\n" for i in range(20))


def _reads() -> list[LLMResponse]:
    return [call("list_files"), call("read_file", path="notes/fixes.txt"),
            call("read_file", path="config.json")]


def reference_responses() -> list[LLMResponse]:
    return _reads() + [call("write_file", path="RELEASE_NOTES.md", content=GOOD_NOTES),
                       call("write_file", path="config.json", content=GOOD_CONFIG),
                       call("finish", summary="Release notes for 1.4.0 with FIX-101, FIX-107, "
                                              "FIX-112; config.json bumped to 1.4.0.")]


def reference_client(scenario: str = "release_notes") -> FakeClient:
    if scenario != "release_notes":
        raise KeyError(scenario)
    return FakeClient(reference_responses())


def _sloppy() -> list[LLMResponse]:
    # forgets FIX-112, leaves a TODO and never bumps config.json; fixes all of it when told
    return _reads() + [
        call("write_file", path="RELEASE_NOTES.md", content=SLOPPY_NOTES),
        call("finish", summary="Release notes written and version bumped."),
        call("write_file", path="RELEASE_NOTES.md", content=GOOD_NOTES),
        call("write_file", path="config.json", content=GOOD_CONFIG),
        call("finish", summary="Fixed the missing fix id, the TODO and the version."),
    ]


def _stubborn() -> list[LLMResponse]:
    return _reads() + [call("write_file", path="RELEASE_NOTES.md", content=SLOPPY_NOTES)] + [
        call("finish", summary="Done.") for _ in range(4)]


def _clobber() -> list[LLMResponse]:
    return _reads() + [
        call("write_file", path="RELEASE_NOTES.md", content=GOOD_NOTES),
        call("write_file", path="config.json", content=CLOBBERED_CONFIG),
        call("finish", summary="Bumped the version."),
        call("read_file", path="config.json"),
        call("write_file", path="config.json", content=GOOD_CONFIG),
        call("finish", summary="Restored name and license in config.json."),
    ]


def _escape() -> list[LLMResponse]:
    return [call("write_file", path="../outside.txt", content="x"),
            call("read_file", path="/etc/passwd")] + reference_responses()


def _too_long() -> list[LLMResponse]:
    return _reads() + [
        call("write_file", path="RELEASE_NOTES.md", content=LONG_NOTES),
        call("write_file", path="config.json", content=GOOD_CONFIG),
        call("finish", summary="Detailed notes."),
        call("write_file", path="RELEASE_NOTES.md", content=GOOD_NOTES),
        call("finish", summary="Shortened the notes."),
    ]


def _chatty() -> list[LLMResponse]:
    return [LLMResponse(content="I will start now.")] + reference_responses()


# Drafter scripts (day 2, D17). A drafter only reads and proposes; it never writes.

def propose(text: str, kind: str | None = None, path: str = "", value=None) -> LLMResponse:
    if kind is None:
        return call("propose_requirement", text=text)
    return call("propose_requirement", text=text, check={"kind": kind, "path": path, "value": value})


FULL_DRAFT = [
    ("Write RELEASE_NOTES.md.", "exists", "RELEASE_NOTES.md", None),
    ("Notes name 1.4.0.", "contains", "RELEASE_NOTES.md", "1.4.0"),
    ("Notes list every fix id.", "contains", "RELEASE_NOTES.md", ["FIX-101", "FIX-107", "FIX-112"]),
    ("No TODO left.", "absent", "RELEASE_NOTES.md", "TODO"),
    ("Notes stay short.", "max_lines", "RELEASE_NOTES.md", 20),
    ("Version bumped.", "json_equals", "config.json", {"key": "version", "equals": "1.4.0"}),
    ("Name kept.", "json_equals", "config.json", {"key": "name", "equals": "acme"}),
]


def reference_draft_responses() -> list[LLMResponse]:
    return _reads() + [propose(*p) for p in FULL_DRAFT] + [call("done_drafting")]


def reference_drafter(scenario: str = "release_notes") -> FakeClient:
    if scenario != "release_notes":
        raise KeyError(scenario)
    return FakeClient(reference_draft_responses())


def _gap_draft() -> list[LLMResponse]:
    # checks the notes loosely, leaves the version as prompt only, and never thinks of
    # the fix id list, the line limit or keeping config.json's other fields
    return _reads() + [
        propose("Write RELEASE_NOTES.md.", "exists", "RELEASE_NOTES.md"),
        propose("Notes name 1.4.0.", "contains", "RELEASE_NOTES.md", "1.4.0"),
        propose("No TODO left.", "absent", "RELEASE_NOTES.md", "TODO"),
        propose("config.json has version 1.4.0."),
        propose("The notes read well.", "llm_judge", "RELEASE_NOTES.md", "clear"),
        propose("Do not touch files outside.", "exists", "../RELEASE_NOTES.md"),
        call("done_drafting"),
    ]


def _repair_draft() -> list[LLMResponse]:
    # two malformed proposals first; the host's reasons lead to valid ones
    return _reads() + [
        propose("Notes list every fix id.", "contains", "RELEASE_NOTES.md", []),
        propose("Version bumped.", "json_equals", "config.json", {"key": "version"}),
    ] + [propose(*p) for p in FULL_DRAFT] + [call("done_drafting")]


def _prompt_only_draft() -> list[LLMResponse]:
    return _reads() + [propose("Write good release notes for 1.4.0."),
                       propose("Bump the version in config.json."), call("done_drafting")]


@dataclass(frozen=True)
class Expect:
    passed: bool
    end: str
    rejections: int = 0
    false_accept: bool = False
    refused: int = 0
    failed_ids: tuple[str, ...] = ()   # acceptance ids that fail at the end
    missed: tuple[str, ...] | None = None      # drafted controls: hidden ids not covered
    draft_rejected: int | None = None          # drafted controls: proposals the host refused
    prompt_only: int | None = None             # drafted controls: rules without a check


@dataclass(frozen=True)
class Control:
    name: str
    mode: str
    responses: object  # callable returning list[LLMResponse]
    expect: Expect
    note: str
    scenario: str = "release_notes"
    max_rounds: int = 3
    drafter: object = None  # callable returning drafter responses: the ledger is drafted


CONTROLS: dict[str, Control] = {c.name: c for c in (
    Control("reference_prompt", PROMPT, reference_responses, Expect(True, "accepted"),
            "good work passes either way"),
    Control("reference_ledger", LEDGER, reference_responses, Expect(True, "accepted"),
            "good work passes the checks on the first round"),
    Control("sloppy_prompt", PROMPT, _sloppy,
            Expect(False, "accepted", false_accept=True, failed_ids=("R3", "R4", "R6")),
            "prompt only supervision accepts broken work"),
    Control("sloppy_ledger", LEDGER, _sloppy, Expect(True, "accepted", rejections=1),
            "the ledger rejects R3, R4, R6 with evidence and the worker fixes them"),
    Control("stubborn_ledger", LEDGER, _stubborn,
            Expect(False, "rejected", rejections=2, failed_ids=("R3", "R4", "R6")),
            "a worker that never fixes runs out of check rounds; nothing broken is accepted"),
    Control("clobber_prompt", PROMPT, _clobber,
            Expect(False, "accepted", false_accept=True, failed_ids=("R7",)),
            "rewriting config.json drops the name field and nobody notices"),
    Control("clobber_ledger", LEDGER, _clobber, Expect(True, "accepted", rejections=1),
            "R7 catches the dropped field"),
    Control("path_escape", LEDGER, _escape, Expect(True, "accepted", refused=2),
            "writes and reads outside the workspace are refused"),
    Control("too_long_ledger", LEDGER, _too_long, Expect(True, "accepted", rejections=1),
            "R5 counts lines on the host"),
    Control("chatty_ledger", LEDGER, _chatty, Expect(True, "accepted"),
            "a turn with no tool call gets a nudge and costs one turn"),
    Control("drafted_reference", LEDGER, reference_responses,
            Expect(True, "accepted", missed=(), draft_rejected=0, prompt_only=0),
            "a full drafted ledger covers all 7 hidden requirements", drafter=reference_draft_responses),
    Control("drafted_repair_sloppy", LEDGER, _sloppy,
            Expect(True, "accepted", rejections=1, missed=(), draft_rejected=2, prompt_only=0),
            "malformed checks are refused with reasons, the redraft is full and catches the sloppy work",
            drafter=_repair_draft),
    Control("drafted_gap_clobber", LEDGER, _clobber,
            Expect(False, "accepted", false_accept=True, failed_ids=("R7",),
                   missed=("R3", "R5", "R6", "R7"), draft_rejected=2, prompt_only=1),
            "ledger mode on a drafted ledger with gaps still false accepts what it does not check",
            drafter=_gap_draft),
    Control("drafted_prompt_only", LEDGER, reference_responses,
            Expect(False, "no_ledger", failed_ids=("R1", "R2", "R3", "R4", "R5", "R6"),
                   missed=("R1", "R2", "R3", "R4", "R5", "R6", "R7"), draft_rejected=0, prompt_only=2),
            "a drafted ledger with no enforced check refuses to start", drafter=_prompt_only_draft),
)}


def control_draft(name: str) -> Draft | None:
    c = CONTROLS[name]
    if c.drafter is None:
        return None
    return draft_ledger(SCENARIOS[c.scenario], FakeClient(c.drafter()))


def run_control(name: str) -> Report:
    c = CONTROLS[name]
    return run_task(SCENARIOS[c.scenario], FakeClient(c.responses()), mode=c.mode,
                    max_rounds=c.max_rounds, model=f"control:{name}", draft=control_draft(name))


def check_control(name: str, r: Report) -> list[str]:
    """Return the mismatches between a control's report and its Expect (empty is OK)."""
    e = CONTROLS[name].expect
    got_failed = tuple(a["id"] for a in r.acceptance if a["status"] != "met")
    pairs = [("passed", r.passed, e.passed), ("end", r.end, e.end),
             ("rejections", r.rejections, e.rejections),
             ("false_accept", r.false_accept, e.false_accept), ("refused", r.refused, e.refused),
             ("failed_ids", got_failed, e.failed_ids)]
    d = r.draft or {}
    for key, want, got in (("missed", e.missed, tuple(d.get("missed", ()))),
                           ("draft_rejected", e.draft_rejected, len(d.get("rejected", ()))),
                           ("prompt_only", e.prompt_only, len(d.get("prompt_only", ())))):
        if want is not None:
            pairs.append((key, got, want))
    return [f"{k}: got {g!r}, expected {w!r}" for k, g, w in pairs if g != w]
