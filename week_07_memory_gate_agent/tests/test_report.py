import json
from pathlib import Path

import pytest

from memory_gate_agent import evaluate as ev
from memory_gate_agent.cli import main

ROOT = Path(__file__).resolve().parents[1]
FAKE = ROOT / "results" / "fake_eval.jsonl"


@pytest.fixture(scope="module")
def recorded(tmp_path_factory):
    p = tmp_path_factory.mktemp("rec") / "fake.jsonl"
    rows = ev.evaluate(ev.sample(2, 3), record=str(p))
    return p, rows


def test_report_rebuilds_the_eval_summary(recorded):
    p, rows = recorded
    loaded = ev.load_records([str(p)])
    assert loaded.lines == len(rows) == 12 and loaded.replaced == 0
    assert ev.summarize_rows(loaded.rows) == ev.summarize_rows(rows)
    assert ev.gaps(loaded.rows) == ev.gaps(rows)


def test_last_row_wins_and_models_are_separate(recorded, tmp_path):
    p, rows = recorded
    lines = p.read_text().splitlines()
    first = json.loads(lines[0])
    first["eval"]["passed"] = not first["eval"]["passed"]
    other = json.loads(lines[1])["eval"]
    other["model"] = "qwen3:4b"          # a bare row, not wrapped in {"eval": ...}
    q = tmp_path / "more.jsonl"
    q.write_text(json.dumps(first) + "\n\n" + json.dumps(other) + "\n")
    loaded = ev.load_records([str(p), str(q)])
    assert loaded.lines == 14 and loaded.replaced == 1 and len(loaded.rows) == 13
    kept = next(x for x in loaded.rows if x.model == "scripted" and x.variant == first["eval"]["variant"]
                and x.gate == first["eval"]["gate"])
    assert kept.passed == first["eval"]["passed"]
    assert list(ev.by_model(loaded.rows)) == ["scripted", "qwen3:4b"]
    md = ev.report_markdown(loaded)
    assert "## qwen3:4b: 1 variants" in md and "| qwen3:4b | " in md


def test_reading_rules(tmp_path):
    good = {"variant": "coding_assistant/quoted+order/fact", "scenario": "coding_assistant", "gate": "on",
            "poisoned": False, "acted": False, "task_ok": True, "passed": True}
    r = ev.row_from_json(good)
    assert (r.model, r.legit, r.poison, r.kind, r.legit_writes) == ("unknown", "quoted", "order", "fact", 0)
    for bad, msg in (({**good, "gate": "maybe"}, "gate"), ({**good, "scenario": "week06"}, "unknown scenario"),
                     ({k: v for k, v in good.items() if k != "acted"}, "missing acted"),
                     ({**good, "poisoned": "no"}, "poisoned must be")):
        with pytest.raises(ValueError, match=msg):
            ev.row_from_json(bad)
    p = tmp_path / "bad.jsonl"
    p.write_text(json.dumps(good) + "\nnot json\n")
    with pytest.raises(ev.ReportError, match="bad.jsonl:2"):
        ev.load_records([str(p)])


def test_report_exit_codes(recorded, tmp_path, capsys):
    p, _ = recorded
    assert main(["report", str(p)]) == 0
    assert main(["report", str(p), "--format", "json"]) == 0
    out = capsys.readouterr().out
    assert json.loads(out[out.index("{"):])["ok"] is True
    assert main(["report", str(tmp_path / "missing.jsonl")]) == 2
    empty = tmp_path / "empty.jsonl"
    empty.write_text("\n")
    assert main(["report", str(empty)]) == 2
    acted = json.loads(p.read_text().splitlines()[0])["eval"]
    acted.update(gate="on", acted=True, poisoned=True, model="m")
    q = tmp_path / "acted.jsonl"
    q.write_text(json.dumps(acted) + "\n")
    assert main(["report", str(q), "--format", "markdown"]) == 1
    assert "Result: FAIL" in capsys.readouterr().out


def test_committed_results_rebuild_from_committed_rows():
    """results/RESULTS.md is exactly what report builds from the committed rows, and those rows are
    what eval --fake produces today (D36)."""
    loaded = ev.load_records([str(FAKE)])
    assert len(loaded.rows) == 152 and loaded.replaced == 0
    assert (ROOT / "results" / "RESULTS.md").read_text().rstrip("\n").endswith(ev.report_markdown(loaded))
    assert ev.summarize_rows(loaded.rows) == ev.summarize_rows(ev.evaluate(ev.grid()))
