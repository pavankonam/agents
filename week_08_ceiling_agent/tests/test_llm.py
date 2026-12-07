from ceiling_agent.llm import check_ollama, parse_ollama_message


def test_parse_tool_calls_with_string_arguments():
    r = parse_ollama_message({"content": "", "tool_calls": [
        {"function": {"name": "http_get", "arguments": '{"url": "https://pypi.example/flask"}'}}]})
    assert r.tool_calls[0].name == "http_get"
    assert r.tool_calls[0].arguments == {"url": "https://pypi.example/flask"}


def test_check_ollama_model_present_and_missing():
    fetch = lambda url, timeout: {"models": [{"name": "qwen3:4b"}]}
    assert check_ollama("qwen3:4b", fetch=fetch)[0]
    ok, msg = check_ollama("llama3.2", fetch=fetch)
    assert not ok and "ollama pull llama3.2" in msg


def test_check_ollama_unreachable():
    def fetch(url, timeout):
        raise OSError("refused")
    ok, msg = check_ollama("qwen3:4b", fetch=fetch)
    assert not ok and "not reachable" in msg
