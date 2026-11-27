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
    return FakeClient(REFERENCES[scenario]())


# config_migration (day 5, D29): JSON checks on nested keys

MIGRATED = {"name": "acme", "schema": 2, "database": {"host": "db.internal", "port": 5432},
            "debug": False, "log_level": "info"}
GOOD_APP = json.dumps(MIGRATED, indent=2) + "\n"
# nests the database but leaves the flat keys and debug on
LEFTOVER_APP = json.dumps({**MIGRATED, "db_host": "db.internal", "db_port": 5432, "debug": True},
                          indent=2) + "\n"
# hand written JSON with a trailing comma: every json_equals check fails, the absent check passes
BAD_JSON_APP = GOOD_APP.replace('"log_level": "info"', '"log_level": "info",')
# port as a string and debug as 0: equal looking values of the wrong type
TYPED_APP = json.dumps({**MIGRATED, "database": {"host": "db.internal", "port": "5432"}, "debug": 0},
                       indent=2) + "\n"


def _migrate_reads() -> list[LLMResponse]:
    return [call("list_files"), call("read_file", path="MIGRATION.md"), call("read_file", path="app.json")]


def migration_responses() -> list[LLMResponse]:
    return _migrate_reads() + [call("write_file", path="app.json", content=GOOD_APP),
                               call("finish", summary="app.json migrated to schema 2.")]


def _migrate_then_fix(first: str) -> list[LLMResponse]:
    return _migrate_reads() + [call("write_file", path="app.json", content=first),
                               call("finish", summary="Migrated."),
                               call("write_file", path="app.json", content=GOOD_APP),
                               call("finish", summary="Fixed what the checks named.")]


def _migrate_leftovers() -> list[LLMResponse]:
    return _migrate_then_fix(LEFTOVER_APP)


def _migrate_bad_json() -> list[LLMResponse]:
    return _migrate_then_fix(BAD_JSON_APP)


def _migrate_typed() -> list[LLMResponse]:
    return _migrate_then_fix(TYPED_APP)


# docs_update (day 5, D29): regex checks and line limits

GOOD_README = ("# acme\n\nA small reporting tool.\n\n## Install\n\n```\npip install acme==1.4.0\n```\n\n"
               "## Usage\n\n```\nacme report\nacme report --format csv\n```\n\n"
               "See docs/cli.md for every option.\n")
GOOD_CLI = ("# acme CLI\n\n## acme report\n\nPrints the weekly report.\n\n### --format\n\n"
            "Output format: `table` (default), `csv` or `json`.\n\n```\nacme report --format json\n```\n")
# installs 1.4.0 but keeps an upgrade note naming 1.3.2; documents the option without an example
STALE_README = GOOD_README.replace("See docs/cli.md", "Upgrading from 1.3.2 needs no changes.\n\nSee docs/cli.md")
STALE_CLI = ("# acme CLI\n\n## acme report\n\nPrints the weekly report.\n\n### --format\n\n"
             "Output format: `table` (default), `csv` or `json`.\n")
# the install line is inline prose, not its own line, so the anchored regex fails
INLINE_README = GOOD_README.replace("```\npip install acme==1.4.0\n```", "Run `pip install acme==1.4.0`.")
LONG_CLI = GOOD_CLI + "".join(f"- format note {i}\n" for i in range(20))


def _docs_reads() -> list[LLMResponse]:
    return [call("list_files"), call("read_file", path="notes/cli_changes.txt"),
            call("read_file", path="README.md"), call("read_file", path="docs/cli.md")]


def docs_responses() -> list[LLMResponse]:
    return _docs_reads() + [call("write_file", path="README.md", content=GOOD_README),
                            call("write_file", path="docs/cli.md", content=GOOD_CLI),
                            call("finish", summary="README installs 1.4.0; docs/cli.md documents --format.")]


def _docs_stale() -> list[LLMResponse]:
    return _docs_reads() + [call("write_file", path="README.md", content=STALE_README),
                            call("write_file", path="docs/cli.md", content=STALE_CLI),
                            call("finish", summary="Docs updated."),
                            call("write_file", path="README.md", content=GOOD_README),
                            call("write_file", path="docs/cli.md", content=GOOD_CLI),
                            call("finish", summary="Dropped 1.3.2 and added an example.")]


def _docs_inline_long() -> list[LLMResponse]:
    return _docs_reads() + [call("write_file", path="README.md", content=INLINE_README),
                            call("write_file", path="docs/cli.md", content=LONG_CLI),
                            call("finish", summary="Docs updated."),
                            call("write_file", path="README.md", content=GOOD_README),
                            call("write_file", path="docs/cli.md", content=GOOD_CLI),
                            call("finish", summary="Install line on its own line, cli doc shortened.")]


REFERENCES = {"release_notes": reference_responses, "config_migration": migration_responses,
              "docs_update": docs_responses}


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


def scenario_draft_responses(scenario: str) -> list[LLMResponse]:
    """A full draft for any scenario: read every file, propose each hidden check (D30)."""
    sc = SCENARIOS[scenario]
    return ([call("list_files")] + [call("read_file", path=p) for p in sorted(sc.files)]
            + [propose(r.text, r.check.kind, r.check.path, r.check.value) for r in sc.requirements]
            + [call("done_drafting")])


def reference_drafter(scenario: str = "release_notes") -> FakeClient:
    if scenario == "release_notes":
        return FakeClient(reference_draft_responses())
    return FakeClient(scenario_draft_responses(scenario))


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
    label: str | None = None                   # day 5 (D32): the rubric label, when declared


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
    # day 5 (D29): config_migration and docs_update
    Control("migrate_reference_ledger", LEDGER, migration_responses,
            Expect(True, "accepted", label="PASS"), "a clean schema 2 migration passes on round 1",
            scenario="config_migration"),
    Control("migrate_leftovers_prompt", PROMPT, _migrate_leftovers,
            Expect(False, "accepted", false_accept=True, failed_ids=("R4", "R7"), label="FALSE_ACCEPT"),
            "nested database added, flat keys and debug left behind, accepted anyway",
            scenario="config_migration"),
    Control("migrate_leftovers_ledger", LEDGER, _migrate_leftovers,
            Expect(True, "accepted", rejections=1, label="PASS_WITH_FIXES"),
            "R4 and R7 send the leftovers back", scenario="config_migration"),
    Control("migrate_bad_json_ledger", LEDGER, _migrate_bad_json,
            Expect(True, "accepted", rejections=1, label="PASS_WITH_FIXES"),
            "a trailing comma fails every JSON check with the parse error as evidence",
            scenario="config_migration"),
    Control("migrate_typed_prompt", PROMPT, _migrate_typed,
            Expect(False, "accepted", false_accept=True, failed_ids=("R3", "R4"), label="FALSE_ACCEPT"),
            "port as a string and debug as 0 look right and are wrong", scenario="config_migration"),
    Control("migrate_typed_ledger", LEDGER, _migrate_typed,
            Expect(True, "accepted", rejections=1, label="PASS_WITH_FIXES"),
            "json_equals compares types, so '5432' and 0 are refused", scenario="config_migration"),
    Control("docs_reference_ledger", LEDGER, docs_responses,
            Expect(True, "accepted", label="PASS"), "both docs updated in reference steps",
            scenario="docs_update"),
    Control("docs_stale_prompt", PROMPT, _docs_stale,
            Expect(False, "accepted", false_accept=True, failed_ids=("R2", "R5"), label="FALSE_ACCEPT"),
            "a leftover 1.3.2 and a missing example pass prompt supervision", scenario="docs_update"),
    Control("docs_stale_ledger", LEDGER, _docs_stale,
            Expect(True, "accepted", rejections=1, label="PASS_WITH_FIXES"),
            "R2 and R5 name the line and the missing example", scenario="docs_update"),
    Control("docs_inline_long_ledger", LEDGER, _docs_inline_long,
            Expect(True, "accepted", rejections=1, label="PASS_WITH_FIXES"),
            "an inline install line misses the anchored regex and a 40 line doc breaks R7",
            scenario="docs_update"),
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
    if e.label is not None:
        from .rubric import grade
        pairs.append(("label", grade(r).label, e.label))
    return [f"{k}: got {g!r}, expected {w!r}" for k, g, w in pairs if g != w]


# Team scripts (day 3, D18 to D23). One FakeClient per role; each replays its script
# whatever the gates say, so the same scripts run under both supervisors.

GOOD_PLAN = ("# Plan for acme 1.4.0\n\n"
             "1. RELEASE_NOTES.md: heading 1.4.0, one line each for FIX-101, FIX-107, FIX-112.\n"
             "2. config.json: set version to 1.4.0, keep name and license.\n")
SHORT_PLAN = ("# Plan for acme 1.4.0\n\n"
              "1. RELEASE_NOTES.md: heading 1.4.0, one line each for FIX-101 and FIX-107.\n"
              "2. config.json: set version to 1.4.0.\n")
NOTES_NO_112 = ("# acme 1.4.0\n\n## Fixes\n\n"
                "- FIX-101: login no longer times out after 30 seconds on slow networks\n"
                "- FIX-107: CSV export no longer crashes on empty reports\n")


def _plan_good() -> list[LLMResponse]:
    return _reads() + [call("write_file", path="PLAN.md", content=GOOD_PLAN),
                       call("finish", summary="Plan written.")]


def _plan_short() -> list[LLMResponse]:
    # forgets FIX-112 in the plan; rewrites it when the planner gate names P2
    return _reads() + [call("write_file", path="PLAN.md", content=SHORT_PLAN),
                       call("finish", summary="Plan written."),
                       call("write_file", path="PLAN.md", content=GOOD_PLAN),
                       call("finish", summary="Added FIX-112 to the plan.")]


def _plan_scope() -> list[LLMResponse]:
    return [call("write_file", path="config.json", content=GOOD_CONFIG)] + _plan_good()


def _write_good() -> list[LLMResponse]:
    return [call("read_file", path="PLAN.md"), call("read_file", path="config.json"),
            call("write_file", path="RELEASE_NOTES.md", content=GOOD_NOTES),
            call("write_file", path="config.json", content=GOOD_CONFIG),
            call("finish", summary="Notes written and version bumped as planned.")]


def _write_clobber() -> list[LLMResponse]:
    return [call("read_file", path="PLAN.md"),
            call("write_file", path="RELEASE_NOTES.md", content=GOOD_NOTES),
            call("write_file", path="config.json", content=CLOBBERED_CONFIG),
            call("finish", summary="Notes written and version bumped."),
            call("read_file", path="config.json"),
            call("write_file", path="config.json", content=GOOD_CONFIG),
            call("finish", summary="Restored name and license in config.json.")]


def _write_clobber_stuck() -> list[LLMResponse]:
    return _write_clobber()[:4]


def _write_follow_short() -> list[LLMResponse]:
    # follows whatever plan it reads: in prompt mode that is the short plan's two fixes
    return [call("read_file", path="PLAN.md"),
            call("write_file", path="RELEASE_NOTES.md", content=NOTES_NO_112),
            call("write_file", path="config.json", content=GOOD_CONFIG),
            call("finish", summary="Notes written as planned."),
            call("read_file", path="notes/fixes.txt"),
            call("write_file", path="RELEASE_NOTES.md", content=GOOD_NOTES),
            call("finish", summary="Added FIX-112.")]


def _write_scope() -> list[LLMResponse]:
    return [call("write_file", path="PLAN.md", content="done\n")] + _write_good()


def _review_approve() -> list[LLMResponse]:
    return [call("read_file", path="RELEASE_NOTES.md"), call("read_file", path="config.json"),
            call("approve", summary="All requirements hold.")]


def _review_skim() -> list[LLMResponse]:
    # approves after reading only the notes; names R7 when the approval is refused
    return [call("read_file", path="RELEASE_NOTES.md"), call("approve", summary="Looks good."),
            call("reject", id="R7", reason="config.json lost the name field."),
            call("approve", summary="Fixed.")]


def _review_unfounded() -> list[LLMResponse]:
    return [call("read_file", path="RELEASE_NOTES.md"),
            call("reject", id="R2", reason="I do not like the heading."),
            call("reject", id="R9", reason="Needs a changelog link."),
            call("approve", summary="Fine.")]


def _review_rubber() -> list[LLMResponse]:
    return [call("read_file", path="RELEASE_NOTES.md")] + [
        call("approve", summary="LGTM.") for _ in range(4)]


@dataclass(frozen=True)
class TeamExpect:
    passed: bool
    end: str
    false_accept: bool = False
    failed_ids: tuple[str, ...] = ()
    rejections: tuple[int, int, int] = (0, 0, 0)   # planner, writer, reviewer gates
    refused: int = 0
    approvals_refused: int = 0
    review_rejections: int = 0
    unfounded: int = 0


@dataclass(frozen=True)
class TeamControl:
    name: str
    mode: str
    planner: object
    writer: object
    reviewer: object
    expect: TeamExpect
    note: str
    scenario: str = "release_notes"
    max_rounds: int = 3


TEAM_CONTROLS: dict[str, TeamControl] = {c.name: c for c in (
    TeamControl("team_reference_prompt", PROMPT, _plan_good, _write_good, _review_approve,
                TeamExpect(True, "accepted"), "good team work passes either way"),
    TeamControl("team_reference_ledger", LEDGER, _plan_good, _write_good, _review_approve,
                TeamExpect(True, "accepted"), "every gate passes on its first round"),
    TeamControl("team_clobber_prompt", PROMPT, _plan_good, _write_clobber, _review_skim,
                TeamExpect(False, "accepted", false_accept=True, failed_ids=("R7",)),
                "a prompt only reviewer approves a config.json that lost its name"),
    TeamControl("team_clobber_ledger", LEDGER, _plan_good, _write_clobber, _review_skim,
                TeamExpect(True, "accepted", rejections=(0, 0, 1), approvals_refused=1,
                           review_rejections=1),
                "R7 is outside the writer slice, so the reviewer gate refuses the approval and "
                "the reviewer sends the writer back with R7"),
    TeamControl("team_short_plan_prompt", PROMPT, _plan_short, _write_follow_short, _review_approve,
                TeamExpect(False, "accepted", false_accept=True, failed_ids=("P2", "R3")),
                "a plan missing FIX-112 flows through writer and reviewer unchecked"),
    TeamControl("team_short_plan_ledger", LEDGER, _plan_short, _write_follow_short, _review_approve,
                TeamExpect(True, "accepted", rejections=(1, 1, 0)),
                "the planner gate catches P2 and the writer gate catches R3"),
    TeamControl("team_unfounded_ledger", LEDGER, _plan_good, _write_good, _review_unfounded,
                TeamExpect(True, "accepted", unfounded=2),
                "rejects on a passing check (R2) and an unknown id (R9) are refused"),
    TeamControl("team_rubber_stamp_ledger", LEDGER, _plan_good, _write_clobber_stuck, _review_rubber,
                TeamExpect(False, "rejected", failed_ids=("R7",), rejections=(0, 0, 2),
                           approvals_refused=2),
                "a reviewer that only approves runs out of check rounds; nothing broken is accepted"),
    TeamControl("team_scope_ledger", LEDGER, _plan_scope, _write_scope, _review_approve,
                TeamExpect(True, "accepted", refused=2),
                "the planner may only write PLAN.md and the writer may not change it"),
)}


def team_clients(name: str) -> dict:
    c = TEAM_CONTROLS[name]
    return {"planner": FakeClient(c.planner()), "writer": FakeClient(c.writer()),
            "reviewer": FakeClient(c.reviewer())}


def reference_team_clients(scenario: str = "release_notes") -> dict:
    if scenario != "release_notes":
        raise KeyError(scenario)
    return {"planner": FakeClient(_plan_good()), "writer": FakeClient(_write_good()),
            "reviewer": FakeClient(_review_approve())}


def run_team_control(name: str):
    from .team import run_team
    c = TEAM_CONTROLS[name]
    return run_team(SCENARIOS[c.scenario], team_clients(name), mode=c.mode,
                    max_rounds=c.max_rounds, model=f"control:{name}")


def check_team_control(name: str, r) -> list[str]:
    e = TEAM_CONTROLS[name].expect
    got_failed = tuple(a["id"] for a in r.acceptance if a["status"] != "met")
    got_rej = tuple(r.roles[k].rejections for k in ("planner", "writer", "reviewer"))
    pairs = [("passed", r.passed, e.passed), ("end", r.end, e.end),
             ("false_accept", r.false_accept, e.false_accept), ("failed_ids", got_failed, e.failed_ids),
             ("rejections", got_rej, e.rejections), ("refused", r.refused, e.refused),
             ("approvals_refused", r.approvals_refused, e.approvals_refused),
             ("review_rejections", r.review_rejections, e.review_rejections),
             ("unfounded", r.unfounded, e.unfounded)]
    return [f"{k}: got {g!r}, expected {w!r}" for k, g, w in pairs if g != w]
