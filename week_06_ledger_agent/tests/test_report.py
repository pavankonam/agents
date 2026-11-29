"""Day 7: report rebuilds the eval summaries from recorded rows (D37 to D39)."""

import json
from pathlib import Path

import pytest

from ledger_agent.agent import MODES
from ledger_agent.cli import main
from ledger_agent.evaluate import run_eval
from ledger_agent.report import ReportError, load_rows, report_json, report_markdown, write_rows

RESULTS = Path(__file__).resolve().parents[1] / "results"


def _record(tmp_path, seeds=(0, 1, 2), name="e.jsonl", **kw):
    res = run_eval(list(seeds), **kw)
    p = tmp_path / name
    write_rows(str(p), res)
    return res, str(p)


def test_round_trip_matches_the_eval_summaries(tmp_path):
    res, p = _record(tmp_path)
    rep = load_rows([p])["fake"].result
    assert len(rep.rows) == len(res.rows) == 72
    for scope in [None, *res.scenarios]:
        for mode in MODES:
            assert rep.summary(mode, scope) == res.summary(mode, scope)
    assert rep.seeds == [0, 1, 2] and rep.drift == [] and rep.leaks == [] and rep.ok


def test_cli_eval_record_then_report(tmp_path, capsys):
    p = tmp_path / "rows.jsonl"
    assert main(["eval", "--fake", "--record", str(p)]) == 0
    assert len(p.read_text().splitlines()) == 72
    capsys.readouterr()
    assert main(["report", str(p)]) == 0
    out = capsys.readouterr().out
    assert "model fake: 72 runs" in out and "ledger runs  36  pass  92%  false accept   0%" in out
    assert out.rstrip().endswith("result: OK")


def test_rerecorded_rows_replace_old_ones(tmp_path):
    _, p = _record(tmp_path, seeds=(0,))
    _record(tmp_path, seeds=(0,))  # same file, appended again
    m = load_rows([p])["fake"]
    assert len(m.result.rows) == 24 and m.replaced == 24


def test_missing_seed_is_seed_zero_and_defaults_apply(tmp_path):
    p = tmp_path / "old.jsonl"
    p.write_text(json.dumps({"model": "m", "scenario": "docs_update", "worker": "model", "mode": "ledger",
                             "label": "PASS", "passed": True, "false_accept": False, "rounds": 1}) + "\n")
    r = load_rows([str(p)])["m"].result
    assert r.seeds == [0] and r.rows[0].failed_ids == () and r.rows[0].steps_over == 0
    assert r.drift == [] and r.ok  # drift is only checked for scripted rows


@pytest.mark.parametrize("line,msg", [
    ("not json", "bad JSON"),
    ('{"model": "m"}', "missing scenario"),
    ('{"scenario": "nope", "worker": "w", "mode": "ledger", "label": "PASS", "passed": true,'
     ' "false_accept": false, "rounds": 1}', "unknown scenario"),
    ('{"scenario": "docs_update", "worker": "w", "mode": "ledger", "label": "OK", "passed": true,'
     ' "false_accept": false, "rounds": 1}', "unknown label"),
    ('{"scenario": "docs_update", "worker": "w", "mode": "ledger", "label": "PASS", "passed": true,'
     ' "false_accept": false, "rounds": 1, "seed": -1}', "bad seed"),
])
def test_bad_lines_are_refused_with_the_line_number(tmp_path, line, msg):
    p = tmp_path / "bad.jsonl"
    p.write_text(line + "\n")
    with pytest.raises(ReportError, match=msg) as exc:
        load_rows([str(p)])
    assert "bad.jsonl:1" in str(exc.value)


def test_cli_exit_codes(tmp_path, capsys):
    assert main(["report", str(tmp_path / "missing.jsonl")]) == 2
    empty = tmp_path / "empty.jsonl"
    empty.write_text("\n")
    assert main(["report", str(empty)]) == 2
    fa = tmp_path / "fa.jsonl"
    fa.write_text(json.dumps({"model": "m", "scenario": "release_notes", "worker": "model", "mode": "ledger",
                              "label": "FALSE_ACCEPT", "passed": False, "false_accept": True,
                              "rounds": 1}) + "\n")
    assert main(["report", str(fa)]) == 1
    assert "release_notes/model/seed 0" in json.dumps(report_json(load_rows([str(fa)])))


def test_memorised_rows_report_drift_and_exit_1(tmp_path):
    _, p = _record(tmp_path, seeds=(0, 1), memorised=True)
    rep = load_rows([p])["fake"].result
    assert len(rep.drift) == 24 and not rep.ledger_false_accepts
    assert main(["report", p]) == 1


def test_two_models_get_their_own_sections(tmp_path):
    _, p = _record(tmp_path, seeds=(0,))
    other = tmp_path / "m.jsonl"
    other.write_text(json.dumps({"model": "qwen3:4b", "scenario": "release_notes", "seed": 1, "worker": "model",
                                 "mode": "prompt", "label": "FALSE_ACCEPT", "passed": False,
                                 "false_accept": True, "rounds": 0, "failed_ids": ["R5"]}) + "\n")
    reps = load_rows([p, str(other)])
    assert list(reps) == ["fake", "qwen3:4b"]
    md = report_markdown(reps)
    assert "| qwen3:4b | prompt | 1 | 0% | 100% | 0.00 |" in md and "## Eval: qwen3:4b, seeds 1 to 1" in md
    assert reps["qwen3:4b"].result.ok  # a prompt mode false accept is the baseline, not a failure


def test_committed_results_rebuild_from_the_committed_rows():
    reps = load_rows([str(p) for p in sorted(RESULTS.glob("*_eval.jsonl"))])
    assert "fake" in reps and len(reps["fake"].result.rows) == 72
    text = (RESULTS / "RESULTS.md").read_text()
    assert report_markdown(reps) in text
