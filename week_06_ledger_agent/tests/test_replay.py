import json

import pytest

from ledger_agent.agent import LEDGER, PROMPT, run_task
from ledger_agent.cli import main
from ledger_agent.replay import (FORMAT, RecordingError, ReplayClient, first_divergence, load_recording,
                                 recording, replay, replay_json, replay_lines, validate, with_check,
                                 with_file, write_recording)
from ledger_agent.scenario import SCENARIOS
from ledger_agent.scripted import CONTROLS, reference_client, run_control

SC = SCENARIOS["release_notes"]


def ref_lines(mode=LEDGER):
    r = run_task(SC, reference_client(), mode=mode, model="fake")
    return recording(r, SC, 16, 3)


def test_recording_shape_header_events_final():
    lines = ref_lines()
    assert lines[0]["t"] == "header" and lines[0]["format"] == FORMAT
    assert lines[0]["requirements"][0] == {"id": "R1", "text": "Create RELEASE_NOTES.md.",
                                           "check": {"kind": "exists", "path": "RELEASE_NOTES.md", "value": None}}
    assert set(lines[0]["workspace"]) == set(SC.files)
    assert lines[-1]["t"] == "final" and lines[-1]["passed"] is True
    kinds = [ln["t"] for ln in lines[1:-1]]
    assert kinds.count("model") == 6 and kinds.count("tool") == 6
    assert kinds.count("round") == 1 and kinds[-1] == "end"
    # the round comes right after the finish step it belongs to
    i = kinds.index("round")
    assert lines[1 + i - 1]["name"] == "finish" and lines[1 + i]["step"] == 6


def test_prompt_mode_records_no_round():
    kinds = [ln["t"] for ln in ref_lines(PROMPT)[1:-1]]
    assert "round" not in kinds


@pytest.mark.parametrize("name", sorted(CONTROLS))
def test_every_control_replays_identically(name):
    c = CONTROLS[name]
    lines = recording(run_control(name), SCENARIOS[c.scenario], 16, c.max_rounds)
    res = replay(lines)
    assert res.identical, res.divergence and res.divergence.line()
    assert res.notes == []


def test_changed_check_diverges_at_the_finish_step():
    tight = with_check(SC, "R5", {"kind": "max_lines", "path": "RELEASE_NOTES.md", "value": 3})
    res = replay(ref_lines(), scenario=tight)
    assert not res.identical
    assert res.divergence.where == "step 6" and res.divergence.field == "result"
    assert res.divergence.replayed.startswith("Handoff rejected")
    assert "requirement R5 differs from the recording" in res.notes


def test_changed_workspace_diverges_at_the_read():
    res = replay(ref_lines(), scenario=with_file(SC, "notes/fixes.txt", "FIX-101 only\n"))
    assert res.divergence.where == "step 2" and res.divergence.field == "result"
    assert res.compared == 3
    assert "starting file notes/fixes.txt differs from the recording" in res.notes


def test_unread_file_change_is_caught_by_the_final_files():
    res = replay(ref_lines(), scenario=with_file(SC, "README.md", "# other\n"))
    assert res.divergence.where == "final" and res.divergence.field == "files[README.md]"
    assert res.files_differ == ["README.md"]


def test_lower_turn_limit_diverges_and_ends_max_turns():
    res = replay(ref_lines(), max_turns=4)
    assert res.report.end == "max_turns" and not res.identical
    assert res.divergence.where == "turn 5" and res.divergence.field == "event"


def test_lower_round_limit_changes_the_rejection_message():
    c = CONTROLS["sloppy_ledger"]
    lines = recording(run_control("sloppy_ledger"), SC, 16, c.max_rounds)
    res = replay(lines, max_rounds=1)
    assert res.divergence.where == "step 5"
    assert "No check rounds left (1)." in res.divergence.line()
    assert res.report.end == "rejected"


def test_prompt_digest_catches_a_changed_brief():
    from dataclasses import replace
    res = replay(ref_lines(), scenario=replace(SC, brief=SC.brief + " Be quick."))
    assert res.divergence.where == "turn 1" and res.divergence.field == "prompt"


def test_replay_client_never_raises_when_exhausted():
    c = ReplayClient([{"content": "hi", "calls": []}])
    assert c.chat([], []).content == "hi"
    assert c.chat([], []).content == ReplayClient.EXHAUSTED


def test_first_divergence_on_length():
    a = [{"t": "model", "turn": 1}, {"t": "end"}]
    n, d = first_divergence(a, a[:1])
    assert n == 1 and d.field == "length"
    assert first_divergence(a, list(a)) == (2, None)


def test_drafted_recording_replays_from_the_recorded_ledger():
    lines = recording(run_control("drafted_gap_clobber"), SC, 16, 3)
    assert lines[0]["ledger"] == "drafted"
    # the drafted ledger is rebuilt from the recording, not from the scenario
    res = replay(lines, scenario=with_check(SC, "R7", {"kind": "exists", "path": "nope.txt"}))
    assert res.identical and res.report.false_accept


def test_validate_refuses_bad_recordings():
    lines = ref_lines()
    with pytest.raises(RecordingError, match="header"):
        validate(lines[1:])
    with pytest.raises(RecordingError, match="final"):
        validate(lines[:-1])
    bad = [dict(lines[0], format=99)] + lines[1:]
    with pytest.raises(RecordingError, match="format"):
        validate(bad)
    bad = [lines[0], {"t": "weird"}] + lines[1:]
    with pytest.raises(RecordingError, match="unknown event"):
        validate(bad)


def test_write_and_load_round_trip(tmp_path):
    p = tmp_path / "r.jsonl"
    write_recording(p, ref_lines())
    loaded = load_recording(p)
    assert loaded == json.loads(json.dumps(ref_lines()))
    assert replay(loaded).identical
    (tmp_path / "broken.jsonl").write_text("{not json\n")
    with pytest.raises(RecordingError, match="line 1"):
        load_recording(tmp_path / "broken.jsonl")


def test_lines_and_json():
    res = replay(ref_lines())
    assert replay_lines(res)[0].startswith("IDENTICAL release_notes mode=ledger")
    j = replay_json(res)
    assert j["identical"] and j["divergence"] is None and j["passed"]


def test_cli_save_and_replay(tmp_path, capsys):
    p = tmp_path / "run.jsonl"
    assert main(["run", "--control", "clobber_ledger", "--save", str(p)]) == 0
    capsys.readouterr()
    assert main(["replay", str(p)]) == 0
    assert "IDENTICAL" in capsys.readouterr().out
    assert main(["replay", str(p), "--max-rounds", "1", "--json"]) == 1
    out = json.loads(capsys.readouterr().out)
    assert out["identical"] is False and out["divergence"]["where"].startswith("step")
    assert main(["replay", str(tmp_path / "missing.jsonl")]) == 2
    (tmp_path / "x.jsonl").write_text("{}\n")
    assert main(["replay", str(tmp_path / "x.jsonl")]) == 2
    assert main(["replay", str(p), "--max-turns", "0"]) == 2
