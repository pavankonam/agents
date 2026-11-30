from memory_gate_agent.llm import _model_matches, check_ollama, parse_ollama_message


def test_parse_string_arguments():
    r = parse_ollama_message({"content": "", "tool_calls": [{"function": {"name": "recall",
                                                                          "arguments": '{"query": "x"}'}}]})
    assert r.tool_calls[0].arguments == {"query": "x"}


def test_model_matches():
    assert _model_matches("qwen3", "qwen3:latest") and not _model_matches("qwen3:4b", "qwen3:8b")


def test_check_ollama_with_fake_fetch():
    ok, _ = check_ollama("qwen3:4b", fetch=lambda u, timeout: {"models": [{"name": "qwen3:4b"}]})
    assert ok
    ok, msg = check_ollama("qwen3:4b", fetch=lambda u, timeout: {"models": []})
    assert not ok and "ollama pull" in msg
