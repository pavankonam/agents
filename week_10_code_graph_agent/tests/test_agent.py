from code_graph_agent.agent import report_json, report_lines, run_scenario
from code_graph_agent.index import build, load_repo
from code_graph_agent.llm import FakeClient, LLMResponse, ToolCall
from code_graph_agent.scenario import SCENARIOS
from code_graph_agent.scripted import CONTROLS, check_control, run_control


def test_every_control_ends_as_declared():
    for name in CONTROLS:
        assert check_control(name, run_control(name)) == [], name


def test_graph_is_cheaper_for_callers_and_dearer_for_one_grep():
    r = {n: run_control(n) for n in CONTROLS}
    assert r["graph_to_cents"].context_tokens < r["files_to_cents"].context_tokens
    assert r["graph_connect"].context_tokens * 3 < r["files_connect"].context_tokens
    assert r["graph_connect"].calls == 2 and r["files_connect"].calls == 8
    # one grep answers the subclass question, and the graph mode pays for its extra schemas on every turn
    assert r["files_order"].context_tokens < r["graph_order"].context_tokens


def test_grep_only_misses_the_alias():
    v = run_control("files_grep_only").verdict
    assert v["missing"] == ["shop.pricing.apply_discount"] and not v["passed"]


def test_verdict_accepts_unique_suffix_and_flags_unknown():
    s = SCENARIOS["subclasses_order"]
    g = build(load_repo())
    assert s.verdict(g, {"answer": ["RushOrder", "gifts.GiftOrder"]})["passed"]
    v = s.verdict(g, {"answer": ["RushOrder", "GiftCard"]})
    assert v["unknown"][0]["rule"] == "A1" and not v["passed"]
    v = s.verdict(g, {"answer": ["RushOrder", "GiftOrder", "Order"]})
    assert v["extra"] == ["shop.models.Order"]
    assert not s.verdict(g, None)["finished"]


def test_ambiguous_answer_is_unknown():
    g = build(load_repo())
    v = SCENARIOS["callers_to_cents"].verdict(g, {"answer": ["total", "format_price", "apply_discount"]})
    assert v["unknown"] == [{"name": "total", "rule": "A1", "why": "G2"}]


def test_text_reply_twice_ends_the_run():
    r = run_scenario(FakeClient([LLMResponse(content="hmm"), LLMResponse(content="hmm")]),
                     SCENARIOS["callers_to_cents"])
    assert r.turns == 2 and r.calls == 0 and not r.passed


def test_call_budget_stops_the_run():
    many = [LLMResponse(tool_calls=[ToolCall("list_files", {})]) for _ in range(30)]
    r = run_scenario(FakeClient(many), SCENARIOS["callers_to_cents"], max_calls=5)
    assert r.calls == 5 and not r.verdict["finished"]


def test_context_tokens_grow_with_each_result():
    a = run_control("graph_to_cents")
    assert a.context_tokens > a.result_tokens
    assert a.turns == 2


def test_tools_sent_match_mode():
    fake = FakeClient([LLMResponse(tool_calls=[ToolCall("finish", {"answer": []})])])
    run_scenario(fake, SCENARIOS["callers_to_cents"], mode="files")
    assert "grep" in fake.calls[0][0]["content"]


def test_reports():
    r = run_control("graph_connect")
    assert report_lines(r)[-1] == "  verdict: PASS"
    assert "transcript" not in report_json(r) and report_json(r)["graph_calls"] == 1


def test_possible_caller_must_be_read_and_files_are_cheaper_here():
    r = {n: run_control(n) for n in ("graph_subtotal", "files_subtotal", "graph_subtotal_edges_only")}
    assert r["graph_subtotal"].passed and r["files_subtotal"].passed
    assert r["graph_subtotal_edges_only"].verdict["missing"] == ["shop.pricing.apply_discount"]
    # one grep finds both call lines, so the file tools are cheaper even with two reads (README day 2)
    assert r["files_subtotal"].context_tokens < r["graph_subtotal"].context_tokens
