import json

from ledger_agent.cli import main


def test_list(capsys):
    assert main(["list"]) == 0
    out = capsys.readouterr().out
    assert "release_notes" in out and "R7" in out


def test_controls(capsys):
    assert main(["controls"]) == 0
    assert "33/33 controls as declared" in capsys.readouterr().out


def test_run_fake_both_modes(capsys):
    assert main(["run", "--fake"]) == 0
    assert main(["run", "--fake", "--mode", "prompt"]) == 0
    assert "PASS release_notes mode=prompt" in capsys.readouterr().out


def test_run_control_exit_code_and_json(capsys, tmp_path):
    rec = tmp_path / "r.jsonl"
    assert main(["run", "--control", "sloppy_prompt", "--json", "--record", str(rec)]) == 1
    d = json.loads(capsys.readouterr().out)
    assert d["false_accept"] is True
    assert json.loads(rec.read_text().splitlines()[0])["model"] == "control:sloppy_prompt"


def test_usage_errors():
    assert main(["run", "--mode", "nope"]) == 2
    assert main(["run", "--fake", "--max-rounds", "0"]) == 2
    assert main([]) == 2


def test_live_run_without_ollama_exits_4(monkeypatch):
    monkeypatch.setattr("ledger_agent.cli.check_ollama", lambda m: (False, "down"))
    assert main(["run"]) == 4
    assert main(["check"]) == 4


def test_draft_fake_full_coverage(capsys):
    assert main(["draft", "--fake"]) == 0
    assert "coverage of the hidden acceptance ledger: 7/7" in capsys.readouterr().out
    assert main(["draft", "--fake", "--json"]) == 0
    d = json.loads(capsys.readouterr().out)
    assert d["coverage"] == 1.0 and d["missed"] == [] and d["enforced"] == 7


def test_run_fake_drafted_ledger(capsys):
    assert main(["run", "--fake", "--ledger", "drafted", "--json"]) == 0
    d = json.loads(capsys.readouterr().out)
    assert d["ledger"] == "drafted" and d["draft"]["coverage"] == 1.0 and d["passed"]
    assert [a["id"] for a in d["supervisor"]][0] == "D1"


def test_draft_and_drafted_run_need_ollama(monkeypatch):
    monkeypatch.setattr("ledger_agent.cli.check_ollama", lambda m: (False, "down"))
    assert main(["draft"]) == 4
    assert main(["run", "--ledger", "drafted"]) == 4
    assert main(["run", "--ledger", "nope"]) == 2
