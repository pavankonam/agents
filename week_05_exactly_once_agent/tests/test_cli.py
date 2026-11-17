import io
import json

import pytest

from exactly_once.cli import main, parse_fault


def run(*argv):
    out = io.StringIO()
    code = main(list(argv), out=out)
    return code, out.getvalue()


def test_list_shows_scenario_and_controls():
    code, text = run("list")
    assert code == 0 and "scenario outage_followup" in text and "control lost_outcome" in text


def test_run_fake_passes(tmp_path):
    rec = tmp_path / "r.jsonl"
    code, text = run("run", "--fake", "--record", str(rec))
    assert code == 0 and "PASS" in text
    assert json.loads(rec.read_text())["model"] == "fake"


def test_run_control_json_and_fault_flags():
    code, text = run("run", "--control", "unguarded_retry", "--json")
    assert code == 1 and json.loads(text)["check"]["duplicates"]
    code, text = run("run", "--fake", "--fault", "send_notice:1:timeout_after")
    assert code == 0 and "retries 1, replayed by service 1" in text
    code, text = run("run", "--fake", "--no-guard", "--fault", "send_notice:1:timeout_after")
    assert code == 1 and "DUPLICATE: send_notice" in text


def test_parse_fault():
    assert parse_fault("create_ticket:2:error") == (("create_ticket", 2), "error")
    for bad in ("create_ticket:1", "drop_db:1:error", "send_notice:0:error",
                "send_notice:1:explode"):
        with pytest.raises(Exception):
            parse_fault(bad)


def test_check_reports_unreachable_ollama(monkeypatch):
    import exactly_once.cli as cli
    monkeypatch.setattr(cli, "check_ollama", lambda model: (False, "not reachable"))
    assert run("check") == (4, "not reachable\n")
    assert run("run")[0] == 4


def test_run_with_approver_flags():
    code, text = run("run", "--fake", "--approver", "auto")
    assert code == 0 and "approvals: asked 2, denied 0, refused 0" in text
    code, text = run("run", "--fake", "--approver", "deny")
    assert code == 1 and "missing: send_notice" in text and "denied by deny" in text
    code, text = run("run", "--control", "unguarded_approved_replay")
    assert code == 1 and "approved earlier in the run" in text
