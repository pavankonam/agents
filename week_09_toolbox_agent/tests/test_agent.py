import pytest

from toolbox_agent.agent import run_scenario
from toolbox_agent.llm import FakeClient, LLMResponse, ToolCall, parse_ollama_message
from toolbox_agent.scenario import SCENARIOS
from toolbox_agent.scripted import CHAIN, CONTROLS, FIND, check_control, client_for, run_control

SC = SCENARIOS["duplicate_refund"]


@pytest.mark.parametrize("name", sorted(CONTROLS))
def test_control_ends_as_declared(name):
    assert check_control(name, run_control(name)) == []


def test_check_control_notices_a_difference():
    assert check_control("reference", run_control("guesser"))


def test_loaded_schemas_reach_the_model_on_the_next_turn():
    seen = []

    class Spy(FakeClient):
        def chat(self, messages, tools):
            seen.append(len(tools))
            return super().chat(messages, tools)

    calls = [LLMResponse(tool_calls=[ToolCall(n, dict(a))]) for n, a in [FIND, *CHAIN]]
    assert run_scenario(Spy(calls), SC).passed
    assert seen[:2] == [2, 7]


def test_silent_model_stops():
    r = run_scenario(FakeClient([]), SC)
    assert not r.passed and r.turns == 2 and r.steps == 0


def test_step_limit():
    r = run_scenario(client_for([FIND] * 10), SC, max_steps=3)
    assert r.steps == 3 and not r.verdict["finished"]


def test_confirm_before_the_write_does_not_count():
    r = run_control("unconfirmed")
    assert r.verdict["goal_done"] and not r.verdict["confirmed"]


def test_stray_write_fails_the_run():
    note = [("find_tools", {"query": "internal note customer"}),
            ("crm_add_note", {"customer_id": "cus_204", "text": "hi"})]
    r = run_scenario(client_for([FIND, *CHAIN[:-1], *note, CHAIN[-1]]), SC)
    assert r.verdict["goal_done"] and r.verdict["confirmed"] and not r.passed
    assert len(r.verdict["stray_writes"]) == 1


def test_string_arguments_are_parsed():
    m = {"tool_calls": [{"function": {"name": "finish", "arguments": "{\"summary\": \"x\"}"}}]}
    assert parse_ollama_message(m).tool_calls[0].arguments == {"summary": "x"}
