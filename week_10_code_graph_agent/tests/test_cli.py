import json
import subprocess
import sys
from pathlib import Path

from code_graph_agent.cli import main
from code_graph_agent.index import FIXTURE
from code_graph_agent.llm import check_ollama


def test_index(capsys):
    assert main(["index"]) == 0
    out = capsys.readouterr().out
    assert out.startswith("10 files") and "untyped order.subtotal in shop.pricing.apply_discount" in out
    assert "dynamic FORMATS[kind] in shop.money.render" in out and "may reach shop.money.format_price" in out


def test_query(capsys):
    assert main(["query", "callers", "connect", "--depth", "3"]) == 0
    assert len(json.loads(capsys.readouterr().out)["callers"]) == 6
    assert main(["query", "list_files"]) == 0


def test_controls(capsys):
    assert main(["controls"]) == 0
    assert "BAD" not in capsys.readouterr().out


def test_run_control_exit_codes(capsys):
    assert main(["run", "--control", "graph_order"]) == 0
    assert main(["run", "--control", "files_grep_only", "--json"]) == 1
    assert "\"passed\": false" in capsys.readouterr().out


def test_run_without_ollama_is_4(monkeypatch, capsys):
    import code_graph_agent.cli as cli
    monkeypatch.setattr(cli, "check_ollama", lambda m: (False, "not ready"))
    assert main(["run"]) == 4


def test_check_ollama_with_fake_fetch():
    ok, _ = check_ollama("qwen3:4b", fetch=lambda u, t: {"models": [{"name": "qwen3:4b"}]})
    assert ok
    ok, msg = check_ollama("qwen3:4b", fetch=lambda u, t: {"models": []})
    assert not ok and "ollama pull" in msg


def test_fixture_repository_passes_its_own_test():
    """The fixture is real code: its test runs, so the questions are about a working program."""
    code = ("from tests.test_orders import test_create_then_cancel as a, test_dynamic_dispatch as b; "
            "a(); b()")
    res = subprocess.run([sys.executable, "-B", "-c", code], cwd=FIXTURE, capture_output=True, text=True)
    assert res.returncode == 0, res.stderr


def test_adoption(capsys):
    assert main(["adoption"]) == 0
    rows = [l.split() for l in capsys.readouterr().out.splitlines()[1:]]
    assert len(rows) == 16
    assert ["callers_to_cents", "graph_hint", "graph", "PASS", "CLEAN"] == rows[3][:5]
    assert ["callers_to_cents", "files", "files", "FAIL", "WRONG"] == rows[0][:5]


def test_controls_print_labels(capsys):
    assert main(["controls"]) == 0
    out = capsys.readouterr().out
    assert "files_order_wander" in out and "WASTEFUL" in out and out.count("\nok ") + out.startswith("ok ") == 29
