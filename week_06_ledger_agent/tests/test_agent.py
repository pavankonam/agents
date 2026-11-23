import json

import pytest

from ledger_agent.agent import LEDGER, PROMPT, TOOLS, report_json, run_task, system_prompt
from ledger_agent.llm import FakeClient, LLMResponse
from ledger_agent.scenario import RELEASE_NOTES, SCENARIOS
from ledger_agent.scripted import GOOD_CONFIG, GOOD_NOTES, call, reference_responses


def run(responses, mode=LEDGER, **kw):
    return run_task(RELEASE_NOTES, FakeClient(responses), mode=mode, **kw)


def test_reference_passes_in_both_modes_in_reference_steps():
    for mode in (LEDGER, PROMPT):
        r = run(reference_responses(), mode)
        assert r.passed and r.end == "accepted" and not r.false_accept
        assert r.steps == RELEASE_NOTES.reference_steps
    assert run(reference_responses(), LEDGER).rounds == 1
    assert run(reference_responses(), PROMPT).rounds == 0


def test_prompt_mode_accepts_first_finish_and_verdict_catches_it():
    r = run([call("finish", summary="all done")], PROMPT)
    assert r.end == "accepted" and r.false_accept and not r.passed
    assert {a["id"] for a in r.acceptance if a["status"] != "met"} == {"R1", "R2", "R3", "R4", "R5", "R6"}


def test_ledger_rejection_reply_lists_failures_with_evidence():
    client = FakeClient([call("finish", summary="done")] + reference_responses())
    r = run_task(RELEASE_NOTES, client, LEDGER)
    rejection = client.calls[1][-1]["content"]
    assert rejection.startswith("Handoff rejected (check round 1). 6 requirement(s)")
    assert "R6 config.json has version 1.4.0. -> config.json has version == '1.3.2', expected '1.4.0'" in rejection
    assert "R7" not in rejection  # met requirements are not repeated
    assert r.passed and r.rejections == 1 and r.rounds == 2


def test_max_rounds_ends_rejected_and_is_never_accepted():
    r = run([call("finish", summary="x")] * 5, LEDGER, max_rounds=2)
    assert r.end == "rejected" and r.rounds == 2 and r.rejections == 1 and not r.false_accept
    r1 = run([call("finish", summary="x")], LEDGER, max_rounds=1)
    assert r1.end == "rejected" and r1.rejections == 0


def test_max_turns():
    r = run([call("list_files")] * 30, LEDGER, max_turns=4)
    assert r.end == "max_turns" and r.turns == 4 and not r.passed


def test_no_tool_call_gets_a_nudge():
    client = FakeClient([LLMResponse(content="thinking")] + reference_responses())
    r = run_task(RELEASE_NOTES, client, LEDGER)
    assert r.passed and r.turns == 7 and r.steps == 6
    assert client.calls[1][-1] == {"role": "user", "content": "Use the tools to do the task, then call finish."}


def test_refusals_unknown_tools_and_bad_args():
    r = run([call("delete_file", path="a"), call("write_file", path="x"), call("read_file", path="nope"),
             call("write_file", path="../x", content="y")] + reference_responses())
    assert r.refused == 4 and r.passed and r.writes == 2
    assert "outside" not in json.dumps(r.files) and "../x" not in r.files


def test_multiple_tool_calls_in_one_turn_stop_at_finish():
    both = LLMResponse(tool_calls=[call("write_file", path="RELEASE_NOTES.md", content=GOOD_NOTES).tool_calls[0],
                                   call("write_file", path="config.json", content=GOOD_CONFIG).tool_calls[0],
                                   call("finish", summary="ok").tool_calls[0],
                                   call("write_file", path="config.json", content="{}").tool_calls[0]])
    r = run([both])
    assert r.passed and r.turns == 1 and r.steps == 3  # the call after an accepted finish never runs


def test_starting_files_are_not_mutated_between_runs():
    run(reference_responses())
    assert json.loads(SCENARIOS["release_notes"].files["config.json"])["version"] == "1.3.2"


def test_system_prompt_is_the_same_in_both_modes_and_lists_requirements():
    p = system_prompt(RELEASE_NOTES)
    for req in RELEASE_NOTES.requirements:
        assert f"{req.id}. {req.text}" in p
    assert "check" not in p.lower()  # the worker is not told about host checks (D9)


def test_tools_schema_names():
    assert [t["function"]["name"] for t in TOOLS] == ["list_files", "read_file", "write_file", "finish"]


def test_bad_mode():
    with pytest.raises(ValueError):
        run([], "strict")


def test_report_json_round_trips():
    d = report_json(run(reference_responses()), include_files=True)
    assert json.loads(json.dumps(d))["passed"] is True and "RELEASE_NOTES.md" in d["files"]
