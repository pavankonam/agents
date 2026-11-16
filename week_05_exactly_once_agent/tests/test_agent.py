import json

import pytest

from exactly_once.agent import TOOLS, Run, report_json, report_lines, run_task, validate
from exactly_once.llm import FakeClient, LLMResponse, ToolCall
from exactly_once.scenario import OUTAGE_FOLLOWUP, check_effects
from exactly_once.scripted import CONTROLS, REFERENCE, make_control, reference_client
from exactly_once.service import Effect


def test_reference_passes_with_four_effects():
    r = run_task(reference_client(), OUTAGE_FOLLOWUP)
    assert r.passed and r.end_reason == "finished" and len(r.effects) == 4
    assert r.check.ok and r.journal_counts == {"done": 4}
    assert all(v == 1 for v in r.check.counts.values())


@pytest.mark.parametrize("name", sorted(CONTROLS))
def test_every_control_ends_as_declared(name):
    client, opts, expect = make_control(name)
    r = run_task(client, OUTAGE_FOLLOWUP, **opts)
    assert expect.actual(r) == expect


def test_tools_schema_names():
    assert [t["function"]["name"] for t in TOOLS] == [
        "list_tickets", "get_ticket", "create_ticket", "add_comment", "send_notice",
        "set_status", "finish"]


def test_validate_strips_and_checks():
    assert validate("send_notice", {"channel": " #incidents ", "text": "x", "extra": 1}) == (
        {"channel": "#incidents", "text": "x"}, "")
    assert validate("send_notice", {"channel": "#incidents"})[1] == "send_notice: missing text"
    assert validate("set_status", {"ticket_id": "T-1", "status": "done"})[1].startswith(
        "set_status: status must be one of")
    assert validate("add_comment", {"ticket_id": 5, "text": "x"})[1] == (
        "add_comment: ticket_id must be a string")
    assert validate("finish", "nope")[1] == "finish: arguments must be an object"


def test_whitespace_variant_of_a_write_is_still_a_duplicate():
    run = Run(OUTAGE_FOLLOWUP)
    run.call("send_notice", {"channel": "#incidents", "text": "hi"})
    out = run.call("send_notice", {"channel": "#incidents ", "text": " hi"})
    assert out.ok and "not repeated" in out.content
    assert len(run.service.effects) == 1


def test_invalid_calls_are_refused_and_counted():
    run = Run(OUTAGE_FOLLOWUP)
    assert not run.call("delete_ticket", {}).ok
    assert not run.call("get_ticket", {"ticket_id": "T-404"}).ok
    assert not run.call("send_notice", {"channel": "#nope", "text": "x"}).ok
    assert run.refused == 3 and run.service.effects == []


def test_step_limit_ends_the_run():
    client = FakeClient([LLMResponse(tool_calls=[ToolCall("list_tickets", {})])] * 5)
    r = run_task(client, OUTAGE_FOLLOWUP, max_steps=2)
    assert r.end_reason == "step_limit" and not r.passed and len(r.steps) == 2


def test_tool_errors_reach_the_model():
    client = FakeClient([LLMResponse(tool_calls=[ToolCall("get_ticket", {"ticket_id": "X"})]),
                         LLMResponse(content="done")])
    run_task(client, OUTAGE_FOLLOWUP)
    tool_msgs = [m for m in client.calls[1] if m["role"] == "tool"]
    assert tool_msgs[0]["content"] == "error: unknown ticket 'X'"


def test_check_effects_flags_missing_duplicate_and_unexpected():
    effects = [Effect(1, "create_ticket", {"title": "Postmortem INC-42", "team": "payments",
                                           "ticket_id": "T-101"}),
               Effect(2, "send_notice", {"channel": "#incidents", "text": "T-101 open"}),
               Effect(3, "send_notice", {"channel": "#incidents", "text": "T-101 open"}),
               Effect(4, "add_comment", {"ticket_id": "T-100", "text": "docs/inc-42-timeline"})]
    c = check_effects(OUTAGE_FOLLOWUP, effects)
    assert len(c.missing) == 2  # comment on the new ticket, status
    assert c.duplicates == ["send_notice(channel~'#incidents', text~'$new') x2"]
    assert c.unexpected == ["#4 add_comment(text='docs/inc-42-timeline', ticket_id='T-100')"]


def test_report_lines_and_json():
    client, opts, _ = make_control("unguarded_retry")
    r = run_task(client, OUTAGE_FOLLOWUP, **opts)
    text = "\n".join(report_lines(r))
    assert "FAIL" in text and "guard off" in text and "DUPLICATE: create_ticket" in text
    d = json.loads(report_json(r, "m"))
    assert d["model"] == "m" and d["passed"] is False
    assert d["faults"] == {"create_ticket:1": "timeout_after"}


def test_journal_file_is_written(tmp_path):
    path = tmp_path / "j.jsonl"
    run_task(FakeClient(list(REFERENCE)), OUTAGE_FOLLOWUP, journal_path=path)
    events = [json.loads(x)["event"] for x in path.read_text().splitlines()]
    assert events == ["intent", "attempt", "done"] * 4
