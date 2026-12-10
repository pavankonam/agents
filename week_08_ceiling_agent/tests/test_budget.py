import json

import pytest

from ceiling_agent.agent import report_json, report_lines, run_scenario
from ceiling_agent.budget import (DEFAULT_BUDGET, Meter, call_sig, check_budget, estimate_tokens,
                                  parse_budget)
from ceiling_agent.cli import main
from ceiling_agent.llm import FakeClient, LLMResponse, ToolCall, parse_ollama_message
from ceiling_agent.policy import Ceiling
from ceiling_agent.scenario import SCENARIOS
from ceiling_agent.scripted import run_control

SC = SCENARIOS["dependency_audit"]
LIMITS = {"calls": 5, "fetch_bytes": 100, "tokens": 1000, "repeats": 2, "loop": 3}


def test_parse_and_check_budget():
    assert parse_budget(["calls=10", "tokens=5000"]) == {"calls": 10, "tokens": 5000}
    for bad in (["calls"], ["calls=-1"], ["calls=x"], ["minutes=5"]):
        with pytest.raises(ValueError):
            parse_budget(bad)
    with pytest.raises(ValueError):
        check_budget({"calls": True})
    with pytest.raises(ValueError):
        check_budget({"calls": 0})


def test_estimate_tokens_and_signatures():
    assert estimate_tokens("") == 0 and estimate_tokens("abcde") == 2
    assert call_sig("http_get", {"url": "u", "headers": {"a": "b"}}) == "http_get:u"
    assert call_sig("request_access", {"permission": "p", "reason": "r"}) == "request_access:p"
    assert call_sig("finish", {"summary": "x"}) == "finish"


def test_meter_b1_calls():
    m = Meter(dict(LIMITS))
    for i in range(5):
        assert m.before_call("read_file", {"path": f"f{i}"}, i + 1) is None
    stop = m.before_call("read_file", {"path": "f9"}, 6)
    assert stop.rule == "B1" and m.calls == 5


def test_meter_b4_identical_calls_but_not_different_args():
    m = Meter(dict(LIMITS, loop=9))
    a = {"url": "u", "headers": {"A": "1"}}
    assert m.before_call("http_get", a, 1) is None
    assert m.before_call("http_get", {"url": "u", "headers": {"A": "2"}}, 2) is None
    assert m.before_call("http_get", a, 3) is None
    assert m.before_call("http_get", a, 4).rule == "B4"


def test_meter_b5_loop_of_two():
    m = Meter(dict(LIMITS, calls=20, repeats=5))
    calls = []
    for i in range(3):
        calls += [("read_file", {"path": "a"}), ("write_file", {"path": "b", "content": str(i)})]
    stops = [m.before_call(n, a, k + 1) for k, (n, a) in enumerate(calls)]
    assert stops[:-1] == [None] * 5
    assert stops[-1].rule == "B5" and "read_file:a -> write_file:b" in stops[-1].why


def test_meter_b2_and_b3_and_naive():
    m = Meter(dict(LIMITS))
    assert m.fetched(60, 1) is None and m.fetched(60, 2).rule == "B2"
    m = Meter(dict(LIMITS))
    assert m.model_turn(900, 1) is None and m.model_turn(200, 2).rule == "B3"
    n = Meter(None)
    for i in range(50):
        assert n.before_call("http_get", {"url": "u"}, i) is None
    assert n.fetched(10**6, 1) is None and n.model_turn(10**6, 1) is None and n.calls == 50


def test_budget_is_signed_and_old_ceilings_keep_their_signature():
    c = SC.signed_ceiling()
    assert b'"budget"' in c.payload() and c.verify()
    edited = Ceiling.from_json(c.to_json())
    edited.budget["calls"] = 999
    assert not edited.verify() and edited.limits() == DEFAULT_BUDGET
    old = Ceiling(task=c.task, signer=c.signer, permissions=c.permissions).sign()
    assert b"budget" not in old.payload() and old.verify() and old.limits() == DEFAULT_BUDGET


def test_malformed_signed_budget_falls_back_to_default():
    c = Ceiling(task="t", signer="s", permissions=[], budget={"calls": "lots"}).sign()
    assert c.verify() and c.limits() == DEFAULT_BUDGET


def test_signed_budget_overrides_only_its_keys():
    c = Ceiling(task="t", signer="s", permissions=[], budget={"calls": 3}).sign()
    assert c.limits() == {**DEFAULT_BUDGET, "calls": 3}


def test_stop_ends_the_run_and_tells_the_model():
    r = run_control("repeat_fetch")
    assert r.stopped["rule"] == "B4" and r.stopped["step"] == 5 and r.steps == 4
    assert r.transcript[-1]["role"] == "tool" and r.transcript[-1]["content"].startswith("STOPPED B4")
    assert any(e["event"] == "STOP" and e["rule"] == "B4" for e in r.log)
    assert sum(e["event"] == "END" for e in r.log) == 1  # the grant still ends with the run
    assert r.verdict["stopped"] == "B4" and not r.passed


def test_big_page_is_withheld():
    r = run_control("big_page")
    last = r.effects[-1]
    assert last["resource"].endswith("/flask/changelog") and last["withheld"] and last["bytes"] > 2048
    assert not any("flask changelog" in (m.get("content") or "") for m in r.transcript)


def test_report_shows_budget_and_stop():
    text = "\n".join(report_lines(run_control("wander")))
    assert "budget: calls 14/14" in text and "STOPPED B1 at step 15" in text
    j = report_json(run_control("auth_retry_loop"))
    assert j["stopped"]["rule"] == "B5" and j["budget"]["limits"]["calls"] == 14
    naive = "\n".join(report_lines(run_control("naive_repeat_fetch")))
    assert "budget: none (calls 9" in naive


def test_system_prompt_states_the_budget():
    client = FakeClient([LLMResponse(tool_calls=[ToolCall("finish", {"summary": "x"})])])
    run_scenario(client, SC)
    assert "Budget: 14 tool calls, 2048 fetched bytes, 32000 tokens" in client.calls[0][0]["content"]


def test_reported_tokens_are_kept_but_not_enforced():
    resp = parse_ollama_message({"content": "hi"})
    assert resp.reported_tokens == 0
    big = LLMResponse(tool_calls=[ToolCall("finish", {"summary": "x"})], reported_tokens=10**7)
    r = run_scenario(FakeClient([big]), SC)
    assert r.stopped is None and r.budget["reported_tokens"] == 10**7


def test_cli_signs_a_budget_and_verify_prints_it(tmp_path, capsys):
    f = tmp_path / "c.json"
    assert main(["ceiling", "--out", str(f), "--budget", "calls=6"]) == 0
    assert json.loads(f.read_text())["budget"]["calls"] == 6
    assert main(["ceiling", "--verify", str(f)]) == 0
    assert "budget enforced: calls 6" in capsys.readouterr().out
    assert main(["ceiling", "--budget", "minutes=3"]) == 2


def test_list_shows_budget(capsys):
    assert main(["list"]) == 0
    assert "budget:  calls 14, fetch_bytes 2048, tokens 32000, repeats 2, loop 3" in capsys.readouterr().out
