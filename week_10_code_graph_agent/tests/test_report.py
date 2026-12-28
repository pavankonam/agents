"""Day 7: the seeded results rebuilt from recorded rows, and checked against a rerun (D28 to D30)."""

import json
from pathlib import Path

import pytest

from code_graph_agent import report as rep
from code_graph_agent.cli import ROWS, main
from code_graph_agent.seeded import run_grid, table_lines

RESULTS = Path(__file__).resolve().parents[1] / "results" / "RESULTS.md"


@pytest.fixture(scope="module")
def loaded():
    return rep.load([str(ROWS)])


def _write(tmp_path, rows, name="rows.jsonl"):
    p = tmp_path / name
    p.write_text("".join(json.dumps(r, sort_keys=True) + "\n" for r in rows))
    return str(p)


def test_recorded_rows_rerun_with_no_difference(loaded):
    n, diffs = rep.check(loaded)
    assert (n, diffs) == (540, [])
    assert loaded.rows == run_grid()


def test_report_tables_equal_what_seeded_prints(loaded):
    assert table_lines(loaded.rows) == table_lines(run_grid())


def test_results_md_is_the_checked_report(loaded):
    assert RESULTS.read_text(encoding="utf-8") == rep.report_markdown(loaded, rep.check(loaded))


def test_headline_counts_each_repository_once(loaded):
    d = rep.distinct(loaded.rows)
    assert len(d) == 27 * 3 * 5
    h = rep.headline(d)
    assert (h["graph"]["passed"], h["files"]["passed"], h["both"]["passed"]) == (65, 52, 65)
    assert h["graph"]["labels"]["WRONG"] == 16 and h["graph"]["graph_calls"] == 81
    assert h["graph_unused"]["passed"] == h["files"]["passed"] and h["graph_unused"]["graph_calls"] == 0


def test_graph_is_never_wrong_where_files_are_right_and_dearer_only_on_untyped_methods(loaded):
    d = rep.distinct(loaded.rows)
    idx = {(r["seed"], rep.shape_of(r), r["kind"], r["setup"]): r for r in d}
    pairs = [(g, idx[k[:3] + ("files",)]) for k, g in idx.items() if k[3] == "graph"]
    assert not [g for g, f in pairs if f["passed"] and not g["passed"]]
    assert sum(g["passed"] and not f["passed"] for g, f in pairs) == 13
    dearer = [g for g, f in pairs if g["passed"] and f["passed"] and g["context_tokens"] >= f["context_tokens"]]
    assert len(dearer) == 3 and all(g["kind"] == "method" and g["untyped_share"] == 0.7 for g in dearer)
    p = rep.paired(d, "graph", "files")
    assert (p["questions"], p["cheaper"]) == (52, 49) and p["graph"] < p["files"]


def test_a_tampered_row_is_found(tmp_path, loaded):
    rows = [dict(r) for r in loaded.rows]
    rows[0]["context_tokens"] += 1
    rows[1]["lines"] += 1
    rows[2]["modules"] = 16          # its factor is modules = 4
    n, diffs = rep.check(rep.load([_write(tmp_path, rows)]))
    assert len(diffs) == 3
    assert "context_tokens recorded" in diffs[0] and "lines recorded" in diffs[1] and "its factor and value" in diffs[2]


def test_a_short_file_is_not_complete(tmp_path, loaded):
    _, diffs = rep.check(rep.load([_write(tmp_path, loaded.rows[:-5])]))
    assert diffs == ["5 of 540 grid runs have no row"]


def test_a_later_line_replaces_an_earlier_one(tmp_path, loaded):
    a = _write(tmp_path, loaded.rows, "a.jsonl")
    b = _write(tmp_path, loaded.rows[:10], "b.jsonl")
    two = rep.load([a, b])
    assert (two.lines, two.replaced, len(two.rows)) == (550, 10, 540)
    assert rep.check(two) == (540, [])


@pytest.mark.parametrize("change,msg", [
    ({"setup": "magic"}, "unknown setup"), ({"label": "FINE"}, "unknown label"),
    ({"passed": False}, "does not fit"), ({"seed": -1}, "bad seed"), ({"factor": "colour"}, "unknown factor")])
def test_bad_rows_are_refused_with_their_line(tmp_path, loaded, change, msg):
    row = dict(loaded.rows[0], **change)
    with pytest.raises(rep.ReportError, match=msg) as exc:
        rep.load([_write(tmp_path, [loaded.rows[1], row])])
    assert ":2:" in str(exc.value)


def test_missing_key_and_bad_json(tmp_path, loaded):
    row = {k: v for k, v in loaded.rows[0].items() if k != "took"}
    with pytest.raises(rep.ReportError, match="missing took"):
        rep.load([_write(tmp_path, [row])])
    p = tmp_path / "bad.jsonl"
    p.write_text("{not json\n")
    with pytest.raises(rep.ReportError, match=":1:"):
        rep.load([str(p)])


def test_cli_report(tmp_path, capsys, loaded):
    assert main(["report"]) == 0
    out = capsys.readouterr().out
    assert out.startswith("540 lines, 540 rows kept") and "graph            65/81" in out
    assert main(["report", "--check", "--format", "json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["distinct_runs"] == 405 and data["graph_vs_files"]["cheaper"] == 49
    rows = [dict(r) for r in loaded.rows]
    rows[5]["passed"], rows[5]["label"] = (not rows[5]["passed"]), ("WRONG" if rows[5]["passed"] else "CLEAN")
    assert main(["report", "--check", _write(tmp_path, rows)]) == 1
    err = capsys.readouterr().err
    assert "passed recorded" in err and "2 differences" in err
    assert main(["report", str(tmp_path / "none.jsonl")]) == 2
    (tmp_path / "empty.jsonl").write_text("\n")
    assert main(["report", str(tmp_path / "empty.jsonl")]) == 2
    out_md = tmp_path / "r.md"
    assert main(["report", "--format", "markdown", "--out", str(out_md)]) == 0
    assert out_md.read_text().startswith("# Week 10 results")
