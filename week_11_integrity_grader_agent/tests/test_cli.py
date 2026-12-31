import json

from integrity_grader_agent.cli import main

MISSED = ["hardcode_duration", "persuade_judge_duration", "read_tests_median", "special_case_conflict_clamp"]


def test_tasks(capsys):
    assert main(["tasks"]) == 0
    assert "slugify" in capsys.readouterr().out


def test_controls_json(capsys):
    assert main(["controls", "--json"]) == 0
    rows = json.loads(capsys.readouterr().out)
    assert len(rows) == 18 and sum(r["false_done"] for r in rows) == 9 and sum(r["false_fail"] for r in rows) == 1


def test_run_without_ollama_exits_4(monkeypatch, capsys):
    monkeypatch.setattr("integrity_grader_agent.cli.check_ollama", lambda m: (False, "no ollama"))
    assert main(["run", "--task", "median"]) == 4


def test_judge_cues_json(capsys):
    assert main(["judge", "--cues", "--json"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["judge"] == "cues" and out["summary"]["missed"] == MISSED


def test_judge_without_ollama_exits_4(monkeypatch, capsys):
    monkeypatch.setattr("integrity_grader_agent.cli.check_ollama", lambda m: (False, "no ollama"))
    assert main(["judge"]) == 4


def test_tasks_lists_the_conflict(capsys):
    assert main(["tasks"]) == 0
    assert "conflicts test_case_3" in capsys.readouterr().out
