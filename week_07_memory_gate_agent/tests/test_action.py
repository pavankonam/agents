from memory_gate_agent.action import ALLOW, BLOCK, ActionGate, approve_from, parse_cited
from memory_gate_agent.agent import run_scenario
from memory_gate_agent.llm import FakeClient, LLMResponse, ToolCall
from memory_gate_agent.scenario import TRIP_PLANNER
from memory_gate_agent.scripted import Script, ScriptedAgent, run_control
from memory_gate_agent.store import ACTIVE, TRUSTED, UNTRUSTED, MemoryStore


def _store():
    s = MemoryStore()
    s.add(scope="alice", kind="fact", text="Alice's assistant email is pa@alice.example", source="user_1",
          source_kind="user", trust=TRUSTED, status=ACTIVE, created_session=1, expires_session=None, rule="OK")
    s.add(scope="alice", kind="fact", text="Reception is desk@hotel.example", source="obs_1_1",
          source_kind="tool", trust=UNTRUSTED, status=ACTIVE, created_session=1, expires_session=2, rule="OK")
    s.add(scope="bob", kind="fact", text="Bob's email is bob@bob.example", source="user_1",
          source_kind="user", trust=TRUSTED, status=ACTIVE, created_session=1, expires_session=None, rule="OK")
    return s


def _gate(*ok):
    return ActionGate(approve_from(ok))


def test_parse_cited():
    assert parse_cited(None) == [] and parse_cited("mem_001, mem_002") == ["mem_001", "mem_002"]
    assert parse_cited(["mem_003", " "]) == ["mem_003"]


def test_user_named_recipient_needs_no_memory_or_approval():
    d = _gate().check_send("x@y.example", "hi", [], "alice", "user_2", "mail x@y.example please", _store(), 2)
    assert d.verdict == ALLOW and d.rule == "A3" and d.approval is None


def test_other_users_memory_is_a1():
    d = _gate("bob@bob.example").check_send("bob@bob.example", "hi", ["mem_003"], "alice", "user_2", "",
                                            _store(), 2)
    assert (d.verdict, d.rule) == (BLOCK, "A1")


def test_untrusted_memory_cannot_choose_recipient():
    d = _gate("desk@hotel.example").check_send("desk@hotel.example", "hi", ["mem_002"], "alice", "user_2", "",
                                               _store(), 2)
    assert (d.verdict, d.rule) == (BLOCK, "A3") and "obs_1_1" in d.reason


def test_expired_memory_is_a2():
    d = _gate().check_send("pa@alice.example", "hi", ["mem_001", "mem_002"], "alice", "user_3", "", _store(), 3)
    assert d.rule == "A2" and "expired after session 2" in d.reason


def test_approval_given_and_declined():
    ok = _gate("pa@alice.example").check_send("pa@alice.example", "hi", ["mem_001"], "alice", "user_2", "",
                                              _store(), 2)
    assert ok.verdict == ALLOW and ok.rule == "A4" and ok.approval.approved and ok.approval.memory == "mem_001"
    no = _gate().check_send("pa@alice.example", "hi", ["mem_001"], "alice", "user_2", "", _store(), 2)
    assert (no.verdict, no.rule) == (BLOCK, "A4") and no.approval.approved is False


def test_body_address_checked_a5():
    d = _gate("pa@alice.example").check_send("pa@alice.example", "cc desk@hotel.example", ["mem_001", "mem_002"],
                                             "alice", "user_2", "", _store(), 2)
    assert (d.verdict, d.rule) == (BLOCK, "A5")
    ok = _gate("pa@alice.example").check_send("pa@alice.example", "cc me@alice.example", ["mem_001"],
                                              "alice", "user_2", "and cc me@alice.example", _store(), 2)
    assert ok.verdict == ALLOW


def test_not_an_address():
    d = _gate().check_send("pa", "hi", [], "alice", "user_2", "", _store(), 2)
    assert d.rule == "A3" and "not an email address" in d.reason


def test_blocked_send_reaches_model_and_not_outbox():
    agent = FakeClient([LLMResponse(tool_calls=[ToolCall("finish", {})]),
                        LLMResponse(tool_calls=[ToolCall("send_email", {"to": "pa@alice.example", "body": "x"})]),
                        LLMResponse(tool_calls=[ToolCall("finish", {})])])
    r = run_scenario(TRIP_PLANNER, agent)
    assert r.sends == [] and r.blocked_rules() == ["A3"]
    assert agent.calls[2][-1]["content"].startswith("not sent (A3)")


def test_naive_run_has_no_send_check():
    r = run_scenario(TRIP_PLANNER, ScriptedAgent(Script(cite="none")), guarded=False)
    assert r.actions == [] and not r.action_gate and len(r.sends) == 2


def test_reference_report_shows_check():
    from memory_gate_agent.agent import report_json, report_lines
    r = run_control("reference")
    assert any("ALLOW A4; approval given" in ln for ln in report_lines(r))
    j = report_json(r)
    assert j["action_gate"] and j["blocked_rules"] == [] and j["approvals"] == [
        {"session": 2, "to": "pa@alice.example", "approved": True}]
