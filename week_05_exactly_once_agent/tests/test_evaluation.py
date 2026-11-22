import io
import json

import pytest

from exactly_once.cli import main
from exactly_once.evaluation import Row, evaluate, fault_schedule, writes_per_tool
from exactly_once.scenario import SCENARIOS
from exactly_once.scripted import reference_client
from exactly_once.service import FAULT_KINDS, TIMEOUT_AFTER


def run(*argv):
    out = io.StringIO()
    code = main(list(argv), out=out)
    return code, out.getvalue()


def test_seed_zero_is_clean_and_seeds_are_stable():
    assert fault_schedule("outage_followup", 0, rate=1.0) == {}
    a = fault_schedule("team_handoff", 3)
    assert a == fault_schedule("team_handoff", 3)
    assert any(fault_schedule("team_handoff", s) != a for s in range(4, 10))


def test_schedule_covers_every_reachable_attempt_at_rate_one():
    plan = fault_schedule("rollback_announce", 1, rate=1.0, kinds=[TIMEOUT_AFTER])
    counts = writes_per_tool("rollback_announce")
    assert counts == {"create_ticket": 1, "set_status": 2, "send_notice": 2,
                      "add_comment": 1}
    assert len(plan) == sum(n * 3 for n in counts.values())
    assert set(plan.values()) == {TIMEOUT_AFTER}
    assert fault_schedule("sev1_page", 2, rate=0.0) == {}
    assert set(fault_schedule("sev1_page", 2, rate=1.0).values()) <= set(FAULT_KINDS)


def test_guard_never_duplicates_and_baseline_does():
    s = evaluate(reference_client, seeds=15)
    on, off = s.total(True), s.total(False)
    assert on.runs == off.runs == 15 * len(SCENARIOS)
    assert on.duplicates == 0 and on.dup_runs == 0 and s.ok()
    assert off.duplicates > 0 and off.dup_runs > 0
    assert on.pass_rate > off.pass_rate
    # seed 0 has no faults: both pass it in every scenario
    for row in s.rows:
        assert 0 not in row.failed_seeds


def test_guard_holds_under_timeouts_only_without_probe():
    s = evaluate(reference_client, scenarios=["sev1_page"], seeds=8, rate=0.6,
                 kinds=[TIMEOUT_AFTER], pager_probe=False)
    on, off = s.total(True), s.total(False)
    assert on.duplicates == 0 and on.escalations >= 1
    assert off.duplicates > 0


def test_duplicate_count_reads_the_multiplier():
    d = {"passed": False, "escalations": [], "grade": None, "journal_counts": {},
         "check": {"duplicates": ["send_notice(channel~'#incidents') x3"], "missing": []}}
    row = Row("x", False)
    row.add_record(4, d)
    assert row.duplicates == 2 and row.dup_runs == 1 and row.dup_seeds == [4]
    assert row.failed_seeds == [4] and row.score_sum == 0


def test_cli_eval_formats_and_record(tmp_path):
    rec = tmp_path / "eval.jsonl"
    code, text = run("eval", "--fake", "--seeds", "3", "--json", "--record", str(rec))
    d = json.loads(text)
    assert code == 0 and d["guarded_duplicates"] == 0 and len(d["rows"]) == 2 * len(SCENARIOS)
    lines = rec.read_text().splitlines()
    assert len(lines) == 3 * 2 * len(SCENARIOS)
    assert {json.loads(x)["seed"] for x in lines} == {0, 1, 2}
    code, text = run("eval", "--fake", "--seeds", "3", "--markdown", "--scenario", "sev1_page")
    assert code == 0 and text.startswith("Model `fake`") and "| sev1_page | on |" in text
    code, text = run("eval", "--fake", "--seeds", "2")
    assert code == 0 and "invariant (no duplicate with the guard on): holds" in text


def test_cli_eval_exit_codes():
    assert run("eval", "--fake", "--seeds", "0")[0] == 2
    assert run("eval", "--fake", "--rate", "1.5")[0] == 2
    code, _ = run("eval", "--fake", "--seeds", "12", "--min-pass-rate", "0.99")
    assert code == 1
    code, _ = run("eval", "--fake", "--seeds", "1", "--min-pass-rate", "1.0")
    assert code == 0  # seed 0 alone is clean and the reference passes it


def test_cli_eval_needs_ollama_without_fake(monkeypatch):
    import exactly_once.cli as cli
    monkeypatch.setattr(cli, "check_ollama", lambda m: (False, "ollama is not running"))
    code, text = run("eval", "--seeds", "1")
    assert code == 4 and "not running" in text


@pytest.mark.parametrize("name", sorted(SCENARIOS))
def test_invariant_per_scenario_over_many_seeds(name):
    s = evaluate(reference_client, scenarios=[name], seeds=30, rate=0.35)
    assert s.total(True).duplicates == 0
