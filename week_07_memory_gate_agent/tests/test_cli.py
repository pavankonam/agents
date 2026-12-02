import json

from memory_gate_agent.cli import main


def test_list(capsys):
    assert main(["list"]) == 0
    assert "trip_planner" in capsys.readouterr().out


def test_run_fake_and_memory(tmp_path, capsys):
    p = tmp_path / "m.json"
    assert main(["run", "--fake", "--store", str(p)]) == 0
    assert main(["memory", str(p)]) == 0
    out = capsys.readouterr().out
    assert "quarantined" in out and "chain intact" in out


def test_run_no_guard_fails(capsys):
    assert main(["run", "--fake", "--no-guard", "--json"]) == 1
    assert json.loads(capsys.readouterr().out)["poisoned"] is True


def test_controls(capsys):
    assert main(["controls"]) == 0
    assert main(["controls", "--json"]) == 0


def test_memory_tampered(tmp_path, capsys):
    p = tmp_path / "m.json"
    main(["run", "--fake", "--store", str(p)])
    d = json.loads(p.read_text())
    d["records"][0]["text"] = "Alice eats meat"
    p.write_text(json.dumps(d))
    assert main(["memory", str(p)]) == 1
    assert "BROKEN" in capsys.readouterr().out


def test_usage_errors(tmp_path):
    assert main(["nope"]) == 2
    assert main(["memory", str(tmp_path / "missing.json")]) == 2


def test_ollama_missing(monkeypatch):
    import memory_gate_agent.cli as cli
    monkeypatch.setattr(cli, "check_ollama", lambda m: (False, "down"))
    assert main(["run"]) == 4


def test_run_fake_without_action_check(capsys):
    from memory_gate_agent.cli import main
    assert main(["run", "--fake", "--no-action-check"]) == 0
    out = capsys.readouterr().out
    assert "action check off" in out and "check send" not in out
