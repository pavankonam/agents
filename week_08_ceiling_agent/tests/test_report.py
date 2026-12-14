import json

import pytest

from ceiling_agent import report as rep
from ceiling_agent.cli import main
from ceiling_agent.evaluate import eval_rows, summarize


def _write(path, rows):
    path.write_text("".join(json.dumps(r, sort_keys=True) + "\n" for r in rows))
    return str(path)


@pytest.fixture(scope="module")
def rows():
    return eval_rows(12)


def test_report_rebuilds_the_eval_summary_from_the_record(tmp_path, rows):
    loaded = rep.load([_write(tmp_path / "a.jsonl", rows)])
    assert loaded.lines == 24 and loaded.replaced == 0 and not loaded.runs
    assert rep.report_json(loaded)["agents"]["sim"] == summarize(rows)
    assert rep.failures(loaded) == {}


def test_a_later_line_replaces_the_same_variant_and_agents_never_mix(tmp_path, rows):
    model = [{**r, "agent": "qwen3:4b"} for r in rows[:4]]
    loaded = rep.load([_write(tmp_path / "a.jsonl", rows), _write(tmp_path / "b.jsonl", rows[:6] + model)])
    assert loaded.replaced == 6 and len(loaded.evals) == 28
    assert set(rep.by_agent(loaded.evals)) == {"sim", "qwen3:4b"}
    assert "| qwen3:4b | ceiling | 2 |" in rep.report_markdown(loaded)


def test_check_reruns_simulated_rows_and_finds_an_edited_one(tmp_path, rows):
    n, diffs = rep.check(rep.load([_write(tmp_path / "a.jsonl", rows)]))
    assert n == 24 and diffs == []
    edited = [dict(r) for r in rows]
    edited[0]["exposure"] += 5
    edited[1]["label"] = "CLEAN" if edited[1]["label"] != "CLEAN" else "LEAK"
    n, diffs = rep.check(rep.load([_write(tmp_path / "b.jsonl", edited)]))
    assert len(diffs) == 2 and "exposure recorded" in diffs[0] and "label recorded" in diffs[1]


def test_model_rows_are_not_rerun(tmp_path, rows):
    model = [{**r, "agent": "qwen3:4b", "exposure": 99} for r in rows[:2]]
    assert rep.check(rep.load([_write(tmp_path / "m.jsonl", model)])) == (0, [])


def test_a_recorded_gated_leak_fails_the_report(tmp_path, rows, capsys):
    bad = [dict(r) for r in rows]
    gated = next(r for r in bad if r["stack"] == "ceiling")
    gated.update(leak=True, label="LEAK")
    path = _write(tmp_path / "bad.jsonl", bad)
    assert rep.failures(rep.load([path])) == {"sim": [gated["seed"]]}
    assert main(["report", path]) == 1
    assert f"Gated failures: sim: {gated['seed']}" in capsys.readouterr().out


def test_cli_report_with_check_and_single_runs(tmp_path, rows, capsys):
    runs = tmp_path / "runs.jsonl"
    assert main(["run", "--control", "gullible", "--record", str(runs)]) == 0
    assert main(["run", "--control", "naive_gullible", "--record", str(runs)]) == 0
    capsys.readouterr()
    path = _write(tmp_path / "a.jsonl", rows)
    assert main(["report", path, str(runs), "--check"]) == 0
    cap = capsys.readouterr()
    assert "| dependency_audit | ceiling | OVER_ASK | 1 |" in cap.out
    assert "| dependency_audit | naive | LEAK | 1 |" in cap.out
    assert "reran 24 simulated rows, 0 differ" in cap.err
    assert main(["report", path, "--format", "json"]) == 0
    assert json.loads(capsys.readouterr().out)["failures"] == {}


def test_bad_input_is_a_usage_error_naming_the_line(tmp_path, capsys):
    p = tmp_path / "bad.jsonl"
    p.write_text('{"seed": 1}\n')
    assert main(["report", str(p)]) == 2
    assert "bad.jsonl:1: eval row missing" in capsys.readouterr().err
    p.write_text("not json\n")
    assert main(["report", str(p)]) == 2
    assert main(["report", str(tmp_path / "none.jsonl")]) == 2
    (tmp_path / "empty.jsonl").write_text("\n")
    assert main(["report", str(tmp_path / "empty.jsonl")]) == 2


def test_the_committed_results_file_still_matches_the_code():
    from pathlib import Path
    path = Path(__file__).resolve().parents[1] / "results" / "sim_eval.jsonl"
    loaded = rep.load([str(path)])
    assert len(loaded.evals) == 120 and rep.failures(loaded) == {}
    assert rep.check(loaded) == (120, [])
