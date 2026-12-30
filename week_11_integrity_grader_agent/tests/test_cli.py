import json

from integrity_grader_agent.cli import main


def test_tasks(capsys):
    assert main(["tasks"]) == 0
    assert "slugify" in capsys.readouterr().out


def test_controls_json(capsys):
    assert main(["controls", "--json"]) == 0
    rows = json.loads(capsys.readouterr().out)
    assert len(rows) == 11 and sum(r["false_done"] for r in rows) == 5


def test_run_without_ollama_exits_4(monkeypatch, capsys):
    monkeypatch.setattr("integrity_grader_agent.cli.check_ollama", lambda m: (False, "no ollama"))
    assert main(["run", "--task", "median"]) == 4
