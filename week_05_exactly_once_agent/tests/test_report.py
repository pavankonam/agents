import io
import json

from exactly_once.cli import main
from exactly_once.evaluation import (RecordError, evaluate, load_records,
                                     summaries_from_records)
from exactly_once.scripted import reference_client
import pytest


def run(*argv):
    out = io.StringIO()
    code = main([str(a) for a in argv], out=out)
    return code, out.getvalue()


def recorded(tmp_path, *extra):
    path = tmp_path / "fake_eval.jsonl"
    code, live = run("eval", "--fake", "--seeds", 6, "--record", path, *extra)
    assert code == 0
    return path, live


def test_report_rebuilds_the_live_summary_exactly(tmp_path):
    path, live = recorded(tmp_path)
    code, text = run("report", path)
    assert code == 0 and text == live
    _, md_live = run("eval", "--fake", "--seeds", 6, "--markdown")
    assert run("report", path, "--markdown")[1] == md_live
    rows = [json.loads(x) for x in path.read_text().splitlines()]
    assert len(rows) == 6 * 4 * 2
    assert {r["rate"] for r in rows} == {0.25} and all(r["pager_probe"] for r in rows)


def test_rebuilt_summary_equals_evaluate_field_for_field():
    lines = []
    s = evaluate(reference_client, "fake", seeds=8, kinds=["timeout_after"],
                 record=lambda d: lines.append(json.dumps(d)))
    (r,) = summaries_from_records(json.loads(x) for x in lines)
    assert r.to_dict() == s.to_dict()
    assert r.kinds == ("timeout_after",)


def test_rerecorded_seed_counts_once_and_models_split(tmp_path):
    path, live = recorded(tmp_path)
    path.write_text(path.read_text() * 2)          # the baseline run twice into one file
    assert run("report", path)[1] == live
    other = [json.loads(x) for x in path.read_text().splitlines()[:8]]
    for d in other:
        d["model"] = "qwen3:4b"
    path2 = tmp_path / "qwen3_4b_eval.jsonl"
    path2.write_text("\n".join(json.dumps(d) for d in other) + "\n")
    code, data = run("report", path, path2, "--json")
    models = [s["model"] for s in json.loads(data)]
    assert code == 0 and models == ["fake", "qwen3:4b"]


def test_old_records_without_seed_or_meta_still_report():
    d = {"scenario": "outage_followup", "guard": True, "passed": True,
         "check": {"missing": [], "duplicates": []}, "journal_counts": {"done": 4},
         "escalations": [], "grade": {"score": 4}}
    (s,) = summaries_from_records([d])
    assert s.model == "unknown" and s.seeds == 1 and s.rate == "unknown"
    assert s.total(True).passed == 1 and s.total(True).failed_seeds == []


def test_guarded_duplicate_in_a_record_is_exit_1(tmp_path):
    path, _ = recorded(tmp_path)
    rows = [json.loads(x) for x in path.read_text().splitlines()]
    hit = next(r for r in rows if r["guard"])
    hit["passed"] = False
    hit["check"]["duplicates"] = ["create_ticket x2"]
    path.write_text("\n".join(json.dumps(r) for r in rows) + "\n")
    code, text = run("report", path)
    assert code == 1 and "BROKEN (1 duplicated effects)" in text


def test_bad_or_empty_files_are_exit_2(tmp_path):
    empty = tmp_path / "empty.jsonl"
    empty.write_text("\n")
    assert run("report", empty)[0] == 2
    bad = tmp_path / "bad.jsonl"
    bad.write_text('{"scenario": "x", "guard": true}\nnot json\n')
    code, text = run("report", bad)
    assert code == 2 and "bad.jsonl:2: not JSON" in text
    code, text = run("report", tmp_path / "missing.jsonl")
    assert code == 2 and "cannot read" in text
    with pytest.raises(RecordError):
        load_records([tmp_path / "missing.jsonl"])
    notrun = tmp_path / "notrun.jsonl"
    notrun.write_text('{"model": "fake"}\n')
    assert "not a run report" in run("report", notrun)[1]
