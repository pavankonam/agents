import pytest

from ledger_agent.agent import LEDGER, PROMPT, run_task, system_prompt
from ledger_agent.checks import make_check
from ledger_agent.drafting import (DRAFT_TOOLS, MAX_PROPOSALS, Draft, covers, draft_ledger,
                                   draft_prompt)
from ledger_agent.llm import FakeClient, LLMResponse
from ledger_agent.scenario import RELEASE_NOTES
from ledger_agent.scripted import (FULL_DRAFT, call, propose, reference_draft_responses,
                                   reference_responses)


def C(kind, path, value=None):
    return make_check({"kind": kind, "path": path, "value": value})


def draft(responses):
    return draft_ledger(RELEASE_NOTES, FakeClient(responses))


def test_reference_draft_covers_every_hidden_requirement():
    d = draft(reference_draft_responses())
    assert d.end == "done" and [r.id for r in d.requirements] == [f"D{i}" for i in range(1, 8)]
    assert d.missed == [] and d.coverage() == 1.0
    assert d.covered["R1"] == ["D1", "D2", "D3", "D4", "D5"]  # any check on the file covers exists


@pytest.mark.parametrize("drafted,hidden,ok", [
    (C("contains", "a.md", ["x", "y", "z"]), C("contains", "a.md", ["x", "y"]), True),
    (C("contains", "a.md", "x"), C("contains", "a.md", ["x", "y"]), False),
    (C("max_lines", "a.md", 10), C("max_lines", "a.md", 20), True),
    (C("max_lines", "a.md", 30), C("max_lines", "a.md", 20), False),
    (C("absent", "a.md", "TODO"), C("exists", "a.md"), True),
    (C("exists", "b.md"), C("exists", "a.md"), False),
    (C("json_equals", "c.json", {"key": "version", "equals": "1.4"}),
     C("json_equals", "c.json", {"key": "version", "equals": "1.4.0"}), False),
    (C("regex", "a.md", "1\\.4"), C("contains", "a.md", "1.4"), False),
])
def test_covers_is_at_least_as_strict_on_the_same_file(drafted, hidden, ok):
    assert covers(drafted, hidden) is ok


def test_host_rejects_malformed_and_duplicate_proposals_with_reasons():
    client = FakeClient([
        propose("Judge it.", "llm_judge", "RELEASE_NOTES.md", "nice"),
        propose("Escape.", "exists", "../x.md"),
        propose("", "exists", "RELEASE_NOTES.md"),
        propose("Notes exist.", "exists", "RELEASE_NOTES.md"),
        propose("Notes exist again.", "exists", "./RELEASE_NOTES.md"),
        call("done_drafting"),
    ])
    d = draft_ledger(RELEASE_NOTES, client)
    reasons = [r["reason"] for r in d.rejected]
    assert len(d.requirements) == 1 and len(reasons) == 4
    assert reasons[0].startswith("invalid check: unknown check kind 'llm_judge'")
    assert "inside the workspace" in reasons[1]
    assert reasons[2] == "text must be a non empty sentence"
    assert reasons[3].startswith("duplicate check")
    replies = [m["content"] for m in client.calls[-1] if m["role"] == "tool"]
    assert replies[0].startswith("rejected: invalid check") and replies[3] == "accepted D1: RELEASE_NOTES.md exists"


def test_proposal_without_check_is_recorded_as_prompt_only():
    client = FakeClient([propose("Keep the tone friendly."), call("done_drafting")])
    d = draft_ledger(RELEASE_NOTES, client)
    assert [r.id for r in d.prompt_only] == ["D1"] and d.enforced == []
    assert "prompt only" in client.calls[-1][-1]["content"]
    assert d.missed == [f"R{i}" for i in range(1, 8)]


def test_proposals_are_capped():
    d = draft_ledger(RELEASE_NOTES, FakeClient(
        [propose(f"Line {i}.", "contains", "RELEASE_NOTES.md", f"x{i}")
         for i in range(MAX_PROPOSALS + 2)] + [call("done_drafting")]), max_turns=40)
    assert len(d.requirements) == MAX_PROPOSALS and len(d.rejected) == 2
    assert d.rejected[0]["reason"].startswith("ledger is full")


def test_drafter_cannot_write_and_max_turns_ends_drafting():
    d = draft_ledger(RELEASE_NOTES, FakeClient([call("write_file", path="x", content="y")]
                                               + [LLMResponse(content="thinking")] * 20),
                     max_turns=5)
    assert d.end == "max_turns" and d.turns == 5 and not d.requirements
    assert "unknown tool 'write_file'" in d.trace[0]
    assert "write_file" not in {t["function"]["name"] for t in DRAFT_TOOLS}


def test_draft_prompt_hides_the_acceptance_ledger():
    p = draft_prompt(RELEASE_NOTES)
    assert RELEASE_NOTES.brief in p
    for r in RELEASE_NOTES.requirements:
        assert r.text not in p


def test_worker_reads_drafted_requirements_and_verdict_uses_hidden_ones():
    d = draft([propose("Notes exist.", "exists", "RELEASE_NOTES.md"), call("done_drafting")])
    assert "D1. Notes exist." in system_prompt(RELEASE_NOTES, d.requirements)
    client = FakeClient([call("write_file", path="RELEASE_NOTES.md", content="hi\n"),
                         call("finish", summary="done")])
    r = run_task(RELEASE_NOTES, client, LEDGER, draft=d)
    assert "D1. Notes exist." in client.calls[0][0]["content"]
    assert r.end == "accepted" and r.false_accept and r.ledger == "drafted"
    assert r.draft["missed"] == ["R2", "R3", "R4", "R5", "R6", "R7"]


def test_empty_drafted_ledger_refuses_ledger_mode_but_prompt_mode_runs():
    d = Draft(scenario="release_notes")
    r = run_task(RELEASE_NOTES, FakeClient(reference_responses()), LEDGER, draft=d)
    assert r.end == "no_ledger" and r.turns == 0 and not r.passed and not r.false_accept
    p = run_task(RELEASE_NOTES, FakeClient(reference_responses()), PROMPT, draft=d)
    assert p.end == "accepted" and p.passed


def test_full_draft_matches_the_scenario_checks():
    hidden = [r.check for r in RELEASE_NOTES.requirements]
    drafted = [make_check({"kind": k, "path": p, "value": v}) for _, k, p, v in FULL_DRAFT]
    assert drafted == hidden
