"""Day 5 scenarios: config_migration (JSON checks) and docs_update (regex and line limits)."""

import json

import pytest

from ledger_agent.agent import LEDGER, PROMPT, run_task
from ledger_agent.checks import make_check, run_check
from ledger_agent.drafting import draft_ledger
from ledger_agent.ledger import Ledger
from ledger_agent.scenario import CONFIG_MIGRATION, DOCS_UPDATE, SCENARIOS
from ledger_agent.scripted import (BAD_JSON_APP, GOOD_APP, GOOD_CLI, GOOD_README, INLINE_README, LONG_CLI,
                                   STALE_README, TYPED_APP, reference_client, reference_drafter,
                                   run_control)
from ledger_agent.workspace import Workspace


def failing(scenario, **files):
    ws = Workspace.from_files({**scenario.files, **{k.replace("__", "/"): v for k, v in files.items()}})
    led = Ledger(list(scenario.requirements))
    led.check_all(ws)
    return [e.req.id for e in led.failing()]


def test_three_scenarios_with_seven_requirements_each():
    assert list(SCENARIOS) == ["release_notes", "config_migration", "docs_update"]
    for sc in SCENARIOS.values():
        assert [r.id for r in sc.requirements] == [f"R{i}" for i in range(1, 8)]
        assert all(r.check is not None for r in sc.requirements)


@pytest.mark.parametrize("name", ["config_migration", "docs_update"])
def test_starting_files_fail_and_reference_passes_in_reference_steps(name):
    sc = SCENARIOS[name]
    assert len(failing(sc)) == 5
    for mode in (LEDGER, PROMPT):
        r = run_task(sc, reference_client(name), mode=mode)
        assert r.passed and r.steps == sc.reference_steps


@pytest.mark.parametrize("name", ["config_migration", "docs_update"])
def test_reference_drafter_covers_new_scenarios(name):
    d = draft_ledger(SCENARIOS[name], reference_drafter(name))
    assert d.end == "done" and d.missed == [] and d.rejected == [] and len(d.enforced) == 7


def test_migration_checks_read_nested_keys_and_parse_errors():
    assert failing(CONFIG_MIGRATION, **{"app.json": GOOD_APP}) == []
    assert failing(CONFIG_MIGRATION, **{"app.json": BAD_JSON_APP}) == ["R1", "R2", "R3", "R4", "R5", "R6"]
    flat = json.dumps({"name": "acme", "schema": 2, "db_host": "db.internal", "db_port": 5432,
                       "debug": False, "log_level": "info"})
    assert failing(CONFIG_MIGRATION, **{"app.json": flat}) == ["R2", "R3", "R7"]


def test_json_equals_does_not_mix_bools_and_numbers():
    """D31: Python says 0 == False and 1 == True; JSON does not."""
    assert failing(CONFIG_MIGRATION, **{"app.json": TYPED_APP}) == ["R3", "R4"]
    ws = Workspace.from_files({"a.json": '{"on": true, "n": 1}'})
    assert not run_check(make_check({"kind": "json_equals", "path": "a.json",
                                     "value": {"key": "n", "equals": True}}), ws).ok
    res = run_check(make_check({"kind": "json_equals", "path": "a.json",
                                "value": {"key": "on", "equals": 1}}), ws)
    assert not res.ok and "expected 1" in res.evidence
    assert run_check(make_check({"kind": "json_equals", "path": "a.json",
                                 "value": {"key": "on", "equals": True}}), ws).ok


def test_docs_regex_is_anchored_per_line_and_limits_count_lines():
    assert failing(DOCS_UPDATE, **{"README.md": GOOD_README, "docs__cli.md": GOOD_CLI}) == []
    assert failing(DOCS_UPDATE, **{"README.md": INLINE_README, "docs__cli.md": GOOD_CLI}) == ["R1"]
    assert failing(DOCS_UPDATE, **{"README.md": STALE_README, "docs__cli.md": GOOD_CLI}) == ["R2"]
    assert failing(DOCS_UPDATE, **{"README.md": GOOD_README, "docs__cli.md": LONG_CLI}) == ["R7"]
    assert failing(DOCS_UPDATE, **{"README.md": GOOD_README + "x\n" * 20, "docs__cli.md": GOOD_CLI}) == ["R6"]


def test_bad_json_rejection_names_the_parse_error():
    r = run_control("migrate_bad_json_ledger")
    finish = [e["result"] for e in r.events if e["t"] == "tool" and e["name"] == "finish"][0]
    assert finish.startswith("Handoff rejected (check round 1). 6 requirement(s)")
    assert "app.json is not valid JSON (Expecting property name enclosed in double quotes at line 10)" in finish
    assert "R7" not in finish
