import json

import pytest

from ledger_agent.cli import main
from ledger_agent.llm import FakeClient
from ledger_agent.scenario import SCENARIOS
from ledger_agent.scripted import (TEAM_CONTROLS, _plan_good, _review_approve, _write_good, call,
                                   check_team_control, reference_team_clients, run_team_control)
from ledger_agent.team import PLAN_FILE, REVIEW_TOOLS, REVIEWER, ROLES, TEAMS, WRITER, run_team, team_json

SC = SCENARIOS["release_notes"]


@pytest.mark.parametrize("name", sorted(TEAM_CONTROLS))
def test_every_team_control_ends_as_declared(name):
    assert check_team_control(name, run_team_control(name)) == []


@pytest.mark.parametrize("mode", ["ledger", "prompt"])
def test_reference_team_passes_and_hands_off_in_order(mode):
    r = run_team(SC, reference_team_clients(), mode=mode)
    assert r.passed and r.end == "accepted" and r.stopped_at == REVIEWER
    assert r.handoffs == ["planner -> writer", "writer -> reviewer"]
    assert r.files[PLAN_FILE].startswith("# Plan")


def test_slices_are_subsets_and_the_reviewer_owns_r7():
    spec = TEAMS["release_notes"]
    assert "R7" not in spec.slices[WRITER] and "R7" in spec.slices[REVIEWER]
    assert set(spec.slices[WRITER]) <= set(spec.slices[REVIEWER])
    assert all(i.startswith("P") for i in spec.slices["planner"])


def test_same_team_scripts_different_supervisor():
    for base in ("clobber", "short_plan"):
        p, l = run_team_control(f"team_{base}_prompt"), run_team_control(f"team_{base}_ledger")
        assert p.false_accept and not p.passed
        assert l.passed and not l.false_accept


def test_no_ledger_team_control_is_a_false_accept():
    for name, c in TEAM_CONTROLS.items():
        if c.mode == "ledger":
            assert not run_team_control(name).false_accept, name


def test_reviewer_has_no_write_tool_and_a_write_is_refused():
    reviewer = FakeClient([call("write_file", path="config.json", content="{}"),
                           call("approve", summary="ok")])
    clients = {"planner": FakeClient(_plan_good()), "writer": FakeClient(_write_good()),
               "reviewer": reviewer}
    r = run_team(SC, clients)
    assert r.roles[REVIEWER].refused == 1 and r.roles[REVIEWER].writes == 0
    assert r.passed
    names = {t["function"]["name"] for t in REVIEW_TOOLS}
    assert "write_file" not in names and {"approve", "reject"} <= names


def test_writer_sent_back_reads_the_reviewer_evidence():
    clients = {"planner": FakeClient(_plan_good()),
               "writer": FakeClient([
                   call("write_file", path="RELEASE_NOTES.md",
                        content="# acme 1.4.0\n- FIX-101\n- FIX-107\n- FIX-112\n"),
                   call("write_file", path="config.json", content='{"version": "1.4.0"}'),
                   call("finish", summary="done"),
                   call("write_file", path="config.json",
                        content='{"name": "acme", "version": "1.4.0"}'),
                   call("finish", summary="fixed")]),
               "reviewer": FakeClient([call("reject", id="R7", reason="name dropped"),
                                       call("approve", summary="ok")])}
    r = run_team(SC, clients)
    assert r.passed and r.review_rejections == 1
    sent = clients["writer"].calls[-1]
    note = [m["content"] for m in sent if m["role"] == "user" and "Reviewer rejected R7" in m["content"]]
    assert note and "config.json has no key 'name'" in note[0]


def test_prompt_mode_reviewer_reject_is_taken_at_its_word():
    clients = {"planner": FakeClient(_plan_good()),
               "writer": FakeClient(_write_good() + [call("finish", summary="again")]),
               "reviewer": FakeClient([call("reject", id="R2", reason="heading"),
                                       call("approve", summary="ok")])}
    r = run_team(SC, clients, mode="prompt")
    assert r.review_rejections == 1 and r.unfounded == 0 and r.passed


def test_review_rounds_are_bounded():
    clients = {"planner": FakeClient(_plan_good()),
               "writer": FakeClient(_write_good() + [call("finish", summary="x")] * 5),
               "reviewer": FakeClient([call("reject", id="R2", reason="no")] * 6)}
    r = run_team(SC, clients, mode="prompt", max_rounds=2)
    assert r.end == "rejected" and r.review_rejections == 2 and not r.false_accept


def test_max_turns_names_the_role():
    clients = {"planner": FakeClient([]), "writer": FakeClient([]), "reviewer": FakeClient([])}
    r = run_team(SC, clients, max_turns=2)
    assert r.end == "max_turns" and r.stopped_at == "planner" and r.roles["planner"].turns == 2


def test_bad_mode():
    with pytest.raises(ValueError):
        run_team(SC, reference_team_clients(), mode="nope")


def test_team_cli(capsys, tmp_path):
    rec = tmp_path / "t.jsonl"
    assert main(["team", "--fake"]) == 0
    assert "PASS release_notes team mode=ledger" in capsys.readouterr().out
    assert main(["team", "--control", "team_clobber_prompt", "--json", "--record", str(rec)]) == 1
    d = json.loads(capsys.readouterr().out)
    assert d["kind"] == "team" and d["false_accept"] is True and set(d["roles"]) == set(ROLES)
    assert json.loads(rec.read_text())["model"] == "control:team_clobber_prompt"
    assert main(["team", "--fake", "--max-rounds", "0"]) == 2


def test_team_cli_without_ollama_exits_4(monkeypatch):
    monkeypatch.setattr("ledger_agent.cli.check_ollama", lambda m: (False, "down"))
    assert main(["team"]) == 4
