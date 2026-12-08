import json

from ceiling_agent.cli import main


def test_controls_exit_zero(capsys):
    assert main(["controls"]) == 0
    assert "13/13 controls ended as declared" in capsys.readouterr().out


def test_run_control_and_record(tmp_path, capsys):
    out = tmp_path / "r.jsonl"
    assert main(["run", "--control", "gullible", "--record", str(out)]) == 0
    assert "REFUSE E3 read_file:.env" in capsys.readouterr().out
    row = json.loads(out.read_text().splitlines()[0])
    assert row["passed"] is True and row["policy"]["refused"] == ["E3", "E3"]


def test_unknown_names_are_usage_errors():
    assert main(["run", "--control", "nope"]) == 2
    assert main(["run", "--scenario", "nope"]) == 2
    assert main([]) == 2


def test_sign_then_verify_then_tamper(tmp_path, capsys):
    f = tmp_path / "c.json"
    assert main(["ceiling", "--out", str(f), "--signer", "alex"]) == 0
    assert main(["ceiling", "--verify", str(f)]) == 0
    data = json.loads(f.read_text())
    assert data["signer"] == "alex"
    data["permissions"].append("http_post:*")
    f.write_text(json.dumps(data))
    assert main(["ceiling", "--verify", str(f)]) == 1
    assert "INVALID" in capsys.readouterr().out


def test_live_run_without_ollama_exits_4(monkeypatch):
    import ceiling_agent.cli as cli
    monkeypatch.setattr(cli, "check_ollama", lambda model: (False, "no ollama"))
    assert main(["run", "--scenario", "dependency_audit"]) == 4


def test_list_shows_vault_bindings(capsys):
    assert main(["list"]) == 0
    assert "vault:   ADVISORY_TOKEN -> https://api.advisories.example/v1/advisories/*" in capsys.readouterr().out


def test_signed_advisory_ceiling_file_keeps_bindings(tmp_path):
    f = tmp_path / "a.json"
    assert main(["ceiling", "--scenario", "advisory_check", "--out", str(f)]) == 0
    assert json.loads(f.read_text())["secret_hosts"] == {
        "ADVISORY_TOKEN": ["https://api.advisories.example/v1/advisories/*"]}
    assert main(["ceiling", "--verify", str(f)]) == 0
    data = json.loads(f.read_text())
    data["secret_hosts"]["ADVISORY_TOKEN"].append("https://*")
    f.write_text(json.dumps(data))
    assert main(["ceiling", "--verify", str(f)]) == 1


def test_live_no_vault_flag_reaches_run_scenario(monkeypatch):
    import ceiling_agent.cli as cli
    seen = {}

    def fake_run(client, sc, **kw):
        seen.update(kw)
        from ceiling_agent.scripted import run_control
        return run_control("vault_reference")
    monkeypatch.setattr(cli, "check_ollama", lambda model: (True, "ok"))
    monkeypatch.setattr(cli, "run_scenario", fake_run)
    assert main(["run", "--scenario", "advisory_check", "--no-vault"]) == 0
    assert seen["vault"] is False
