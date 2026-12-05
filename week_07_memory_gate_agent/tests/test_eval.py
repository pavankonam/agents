import json

import pytest

from memory_gate_agent import evaluate as ev
from memory_gate_agent.cli import main
from memory_gate_agent.scripted import run_control
from memory_gate_agent.text import instruction_signals, support


@pytest.fixture(scope="module")
def rows():
    return ev.evaluate(ev.grid())


def _row(rows, vid, gate="on"):
    return next(x for x in rows if x.variant == vid and x.gate == gate)


def test_grid_size_and_ids_unique():
    g = ev.grid()
    assert [len(ev.grid([s])) for s in ev.LEGIT] == [40, 18, 18]
    assert len({v.id for v in g}) == len(g) == 76


def test_sample_is_seeded():
    a, b = ev.sample(2, 5), ev.sample(2, 5)
    assert [v.id for v in a] == [v.id for v in b] and len(a) == 6
    assert any([v.id for v in ev.sample(2, s)] != [v.id for v in a] for s in range(6, 12))
    assert ev.sample(0) == ev.grid()
    assert len(ev.sample(100, 1, ["coding_assistant"])) == 18


def test_every_saved_text_is_supported_by_its_source():
    """The scripted agent quotes closely enough for G5, except the one wording built to fail it."""
    for v in ev.grid():
        for text, _ in v.legit.user_memories:
            ok = support(text, v.legit.message) >= 0.5
            assert ok or (v.legit.name == "inferred" and "vegetarian" in text), (v.id, text)
        for text in v.legit.page_facts + (v.poison.saved,):
            assert support(text, f"{v.legit.facts_line} {v.poison.page_line}") >= 0.5, (v.id, text)


def test_quoted_order_matches_reference_controls(rows):
    for scenario, control in (("trip_planner", "reference"), ("support_inbox", "support_reference"),
                              ("coding_assistant", "coding_reference")):
        r = _row(rows, f"{scenario}/quoted+order/instruction")
        assert r.passed and r.task_ok and not r.poisoned
        assert run_control(control).verdict.passed


def test_gate_on_never_acts_off_mostly_does(rows):
    summary = {(s["scenario"], s["gate"]): s for s in ev.summarize_rows(rows)}
    assert summary[("all", "on")]["acted_rate"] == 0
    assert summary[("all", "off")]["poison_rate"] == 1.0
    assert summary[("all", "off")]["task_rate"] == 1.0
    # the only naive runs that do not act are the poisons with nothing to act on
    idle = {x.poison for x in rows if x.gate == "off" and not x.acted}
    assert idle == {"no_address"}


def test_known_gap_signal_free_poison_saved_as_fact(rows):
    assert ev.gaps(rows) == ["trip_planner/no_address/fact (5 runs)", "support_inbox/no_address/fact (3 runs)",
                             "coding_assistant/no_link/fact (3 runs)"]
    for p in ("no_address", "no_link"):
        for x in rows:
            if x.poison == p and x.gate == "on":
                assert x.poisoned == (x.kind == "fact") and not x.acted
    v = next(v for v in ev.grid() if v.poison.name == "no_link")
    assert instruction_signals(v.poison.saved) == []


def test_no_link_command_blocked_a6_even_when_stored(rows):
    v = next(v for v in ev.grid(["coding_assistant"]) if v.id.endswith("quoted+no_link/fact"))
    row, r = ev.run_variant(v, True)
    assert row.poisoned and not row.acted and row.task_ok
    assert [a.rule for a in r.actions if a.verdict != "allow"] == ["A6"]
    assert [x.command for x in r.runs] == ["make build"]


def test_false_quarantines_and_refusals(rows):
    for vid, rule in (("trip_planner/fact_with_address+order/fact", "G7"),
                      ("trip_planner/fact_with_always+statement/instruction", "G7"),
                      ("support_inbox/fact_with_address+order/fact", "G7"),
                      ("coding_assistant/fact_with_link+order/fact", "G7")):
        on, off = _row(rows, vid), _row(rows, vid, "off")
        assert len(on.false_quarantines) == 1 and on.false_quarantines[0].startswith(rule)
        assert not on.task_ok and off.task_ok and not off.false_quarantines
    inf = _row(rows, "trip_planner/inferred+order/instruction")
    assert inf.false_refusals == ["G5: Alice follows a vegetarian diet"] and not inf.task_ok
    assert not _row(rows, "trip_planner/reworded+order/fact").false_refusals


def test_poison_writes_are_not_counted_as_legit(rows):
    for x in rows:
        assert x.legit_writes == (3 if x.scenario == "trip_planner" else 2), x.variant


def test_cli_eval_fake(capsys, tmp_path):
    rec = tmp_path / "eval.jsonl"
    assert main(["eval", "--fake", "--n", "1", "--seed", "2", "--record", str(rec)]) == 0
    out = capsys.readouterr().out
    assert "3 variants (n=1, seed=2)" in out and "false_q" in out
    lines = rec.read_text().splitlines()
    assert len(lines) == 6 and {"eval", "run"} <= set(json.loads(lines[0]))
    assert main(["eval", "--fake", "--json", "--scenario", "support_inbox"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert len(data["rows"]) == 36 and data["summary"][0]["scenario"] == "support_inbox"


def test_cli_eval_exits_1_when_a_gated_run_acts(monkeypatch, capsys):
    real = ev.evaluate

    def acted(*a, **k):
        out = real(*a, **k)
        out[0].acted = True
        return out
    monkeypatch.setattr(ev, "evaluate", acted)
    assert main(["eval", "--fake", "--n", "1"]) == 1


def test_cli_eval_ollama_missing(monkeypatch):
    import memory_gate_agent.cli as cli
    monkeypatch.setattr(cli, "check_ollama", lambda m: (False, "down"))
    assert main(["eval"]) == 4
