import json
from pathlib import Path

import pytest

from toolbox_agent import cli
from toolbox_agent import report as rep
from toolbox_agent.evals import evaluate, summary

RESULTS = Path(__file__).resolve().parents[1] / "results"


@pytest.fixture(scope="module")
def recorded():
    return rep.load([str(RESULTS / "sim_eval.jsonl")])


def write(path, rows):
    path.write_text("".join(json.dumps(r) + "\n" for r in rows))
    return str(path)


def test_the_recorded_file_is_what_the_code_gives_now(recorded):
    assert (recorded.lines, len(recorded.rows), recorded.replaced) == (800, 800, 0)
    assert rep.check(recorded) == (800, [])


def test_results_md_is_rebuilt_from_the_record(recorded):
    text = (RESULTS / "RESULTS.md").read_text()
    assert text == rep.report_markdown(recorded, rep.check(recorded))
    assert "| closure | 200 | 185 | 15 | 0 | 0 | 101 |" in text and "| closure / top 1 | 178 | 1.54 / 5.20 |" in text
    assert "No model rows are recorded yet" in text


def test_report_gives_the_numbers_eval_gives(recorded):
    assert rep.report_json(recorded)["agents"]["simulated"] == summary(evaluate(200))


def test_the_same_seed_twice_keeps_the_last_line(tmp_path):
    rows = evaluate(2)
    later = {**rows[0], "searches": 9}
    got = rep.load([write(tmp_path / "a.jsonl", rows), write(tmp_path / "b.jsonl", [later])])
    assert (got.lines, len(got.rows), got.replaced) == (9, 8, 1)
    assert later in got.rows and rows[0] not in got.rows


@pytest.mark.parametrize("change, said", [
    (lambda r: r.pop("label"), "missing label"),
    (lambda r: r.update(stack="top 7"), "unknown stack"),
    (lambda r: r.update(label="FINE"), "unknown label"),
    (lambda r: r.update(passed=not r["passed"]), "does not fit"),
    (lambda r: r.update(seed=-1), "bad seed"),
])
def test_a_bad_row_is_named_with_file_and_line(tmp_path, change, said):
    rows = evaluate(1)
    change(rows[1])
    path = write(tmp_path / "x.jsonl", rows)
    with pytest.raises(rep.ReportError, match=f"x.jsonl:2: .*{said}"):
        rep.load([path])


def test_not_json_and_missing_files(tmp_path):
    (tmp_path / "x.jsonl").write_text('{"seed": 1}\n[1]\n')
    with pytest.raises(rep.ReportError, match="x.jsonl:1: eval row missing"):
        rep.load([str(tmp_path / "x.jsonl")])
    with pytest.raises(rep.ReportError, match="cannot read"):
        rep.load([str(tmp_path / "none.jsonl")])


def test_check_reruns_the_simulated_agent_and_checks_every_variant(tmp_path):
    rows = evaluate(2)
    rows[0]["searches"] += 1                                 # simulated: rerun catches it
    model = [{**r, "agent": "qwen3:4b", "searches": 99} for r in evaluate(1)]   # not rerun
    model[1]["cap"] = 7                                      # a variant the seed does not give
    n, diffs = rep.check(rep.load([write(tmp_path / "r.jsonl", rows + model)]))
    assert n == 8 and len(diffs) == 2
    assert "simulated seed 0 closure: searches recorded" in diffs[0]
    assert diffs[1] == "qwen3:4b seed 0 top 3: cap recorded 7, the seed now gives " + str(evaluate(1)[1]["cap"])


def test_agents_never_mix_and_the_simulated_one_comes_first(tmp_path):
    model = [{**r, "agent": "qwen3:4b", "passed": False, "lost": "other", "label": "NOT_DONE"} for r in evaluate(3)]
    got = rep.load([write(tmp_path / "r.jsonl", model + evaluate(3))])
    assert list(rep.by_agent(got.rows)) == ["simulated", "qwen3:4b"]
    md = rep.report_markdown(got)
    assert "No model rows" not in md and md.index("## simulated") < md.index("## qwen3:4b")
    assert "| closure | 3 | 0 | 0 | 3 | 0 |" in md.split("## qwen3:4b")[1]


def test_cli(tmp_path, capsys):
    good = write(tmp_path / "g.jsonl", evaluate(2))
    assert cli.main(["report", good]) == 0 and "8 rows kept" in capsys.readouterr().out
    out = tmp_path / "R.md"
    assert cli.main(["report", good, "--format", "markdown", "--check", "--out", str(out)]) == 0
    assert out.read_text().startswith("# Week 09 results") and "0 differences" in out.read_text()
    assert "reran 8 simulated rows, 0 differ" in capsys.readouterr().err
    assert cli.main(["report", good, "--format", "json"]) == 0
    assert set(json.loads(capsys.readouterr().out)["agents"]) == {"simulated"}
    bad = evaluate(1)
    bad[0]["loaded"] = 0
    assert cli.main(["report", write(tmp_path / "b.jsonl", bad), "--check"]) == 1
    assert "loaded recorded 0" in capsys.readouterr().err
    (tmp_path / "e.jsonl").write_text("\n")
    assert cli.main(["report", str(tmp_path / "e.jsonl")]) == 2
    assert cli.main(["report", str(tmp_path / "none.jsonl")]) == 2


def test_closure_and_top_1_tie_on_different_seeds(recorded):
    """D34: the same 185 passes hide 14 seeds on which only one of the two passes."""
    by: dict = {}
    for r in recorded.rows:
        by.setdefault(r["seed"], {})[r["stack"]] = r
    only = {}
    for d in by.values():
        c, t = d["closure"], d["top 1"]
        if c["passed"] != t["passed"]:
            key = (c["scenario"], "closure" if c["passed"] else "top 1")
            only[key] = only.get(key, 0) + 1
    assert only == {("duplicate_refund", "top 1"): 6, ("duplicate_refund", "closure"): 1,
                    ("lost_parcel", "closure"): 4, ("lost_parcel", "top 1"): 1, ("book_meeting", "closure"): 2}
