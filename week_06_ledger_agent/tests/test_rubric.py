"""Day 5 grading rubric (D32)."""

import json

from ledger_agent.agent import LEDGER, PROMPT, report_json, report_lines, run_task
from ledger_agent.cli import grade_runs, main
from ledger_agent.llm import FakeClient
from ledger_agent.rubric import LABELS, grade, grade_line, label_counts
from ledger_agent.scenario import SCENARIOS
from ledger_agent.scripted import CONTROLS, call, reference_client, run_control


def test_labels_worst_first_and_measures():
    assert LABELS == ("FALSE_ACCEPT", "FAIL", "PASS_WITH_FIXES", "PASS")
    g = grade(run_control("sloppy_prompt"))
    assert (g.label, g.met, g.total, g.steps_over, g.unenforced) == ("FALSE_ACCEPT", 4, 7, -1, 7)
    g = grade(run_control("sloppy_ledger"))
    assert (g.label, g.rounds, g.max_rounds, g.rejections, g.steps_over, g.unenforced) == \
        ("PASS_WITH_FIXES", 2, 3, 1, 2, 0)
    assert grade(run_control("stubborn_ledger")).label == "FAIL"


def test_extra_steps_without_a_rejection_is_pass_with_fixes():
    g = grade(run_control("path_escape"))
    assert g.rejections == 0 and g.steps_over == 2 and g.label == "PASS_WITH_FIXES"
    # a nudged turn costs a turn, not a step, so the chatty control stays PASS
    assert grade(run_control("chatty_ledger")).label == "PASS"


def test_drafted_ledger_counts_prompt_only_and_uncovered():
    g = grade(run_control("drafted_gap_clobber"))
    assert (g.label, g.unenforced, g.uncovered) == ("FALSE_ACCEPT", 1, 4)
    assert "uncovered hidden 4" in grade_line(g)
    g = grade(run_control("drafted_prompt_only"))
    assert (g.label, g.unenforced, g.uncovered, g.steps) == ("FAIL", 2, 7, 0)


def test_every_declared_label_matches_and_new_controls_declare_one():
    for name, c in CONTROLS.items():
        if c.scenario != "release_notes":
            assert c.expect.label is not None, name
        if c.expect.label is not None:
            assert grade(run_control(name)).label == c.expect.label, name


def test_report_lines_and_json_carry_the_grade():
    r = run_task(SCENARIOS["docs_update"], reference_client("docs_update"), mode=LEDGER)
    assert report_lines(r)[2] == ("grade PASS: acceptance 7/7, false accept no, rounds 1/3, "
                                  "steps 7 (+0 vs reference 7), unenforced rules 0")
    d = report_json(r)
    assert d["grade"]["label"] == "PASS" and d["grade"]["reference_steps"] == 7


def test_max_turns_run_is_fail_not_false_accept():
    r = run_task(SCENARIOS["config_migration"], FakeClient([call("list_files")] * 3), mode=PROMPT, max_turns=3)
    g = grade(r)
    assert r.end == "max_turns" and g.label == "FAIL" and not g.accepted


def test_grade_runs_and_cli(capsys):
    runs = grade_runs()
    assert len(runs) == 2 * len(SCENARIOS) + len(CONTROLS)
    counts = label_counts([grade(r) for _, r in runs])
    assert counts == {"FALSE_ACCEPT": 6, "FAIL": 2, "PASS_WITH_FIXES": 10, "PASS": 12}
    assert main(["grade"]) == 0
    out = capsys.readouterr().out
    assert "30 runs: FALSE_ACCEPT 6, FAIL 2, PASS_WITH_FIXES 10, PASS 12" in out
    assert main(["grade", "--scenario", "docs_update", "--json"]) == 0
    d = json.loads(capsys.readouterr().out)
    assert len(d["runs"]) == 6 and d["ledger_false_accepts"] == []
    assert {r["run"] for r in d["runs"] if r["label"] == "FALSE_ACCEPT"} == {"docs_stale_prompt"}


def test_grade_cli_exits_1_on_a_ledger_false_accept(monkeypatch, capsys):
    real = run_control

    def broken(name):
        r = real(name)
        if name == "migrate_reference_ledger":
            r.false_accept, r.passed = True, False
        return r
    monkeypatch.setattr("ledger_agent.cli.run_control", broken)
    assert main(["grade", "--scenario", "config_migration"]) == 1
    assert "ledger mode false accepts on a given ledger: 1" in capsys.readouterr().out
