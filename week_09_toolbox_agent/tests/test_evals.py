import json
from dataclasses import replace

import pytest

from toolbox_agent import cli
from toolbox_agent.catalog import CATALOG, check_catalog
from toolbox_agent.evals import (CAPS, OTHERS, SIZES, STACKS, WORDINGS, breakdown, department, evaluate, run_variant,
                                 summary, variant)
from toolbox_agent.llm import FakeClient, LLMResponse
from toolbox_agent.scenario import SCENARIOS
from toolbox_agent.scripted import PLAYS, run_control


@pytest.fixture(scope="module")
def rows():
    return evaluate(200)


def test_a_seed_fixes_the_variant_and_seeds_cover_every_choice():
    vs = [variant(s) for s in range(200)]
    assert vs == [variant(s) for s in range(200)]
    assert {v.scenario for v in vs} == set(SCENARIOS) and {v.size for v in vs} == set(SIZES)
    assert {v.cap for v in vs} == set(CAPS)
    assert len({v.words["calendar_book"][0] for v in vs}) == 5
    assert all(sorted(v.words[t]) == sorted(WORDINGS[t]) for v in vs[:20] for t in WORDINGS)


def test_catalog_has_the_size_it_says_and_keeps_the_shop():
    for s in range(30):
        v = variant(s)
        c = v.catalog()
        assert len(c) == v.size and CATALOG.items() <= c.items() and c == v.catalog()


def test_other_departments_are_sound_and_cannot_do_part_of_the_job():
    extra = {t.name: t for d in OTHERS for t in department(*d)}
    assert len(extra) == 5 * len(OTHERS) == 200 and not set(extra) & set(CATALOG)
    assert check_catalog(extra) == []
    made = {t for tool in CATALOG.values() for t in tool.produces}
    assert not made & {t for tool in extra.values() for t in (*tool.produces, *tool.needs)}


def test_every_tool_a_task_takes_has_wordings():
    assert {c[0] for _, chain in PLAYS.values() for c in chain} - {"finish"} == set(WORDINGS)


def test_numbers_in_the_readme(rows):
    s = summary(rows)
    assert {k: (x["passed"], x["unconfirmed"], x["first_search"]) for k, x in s.items()} == {
        "closure": (185, 0, 101), "top 3": (101, 23, 150), "top 1": (185, 10, 101), "all": (200, 0, 0)}
    assert all(x["other"] == 0 and x["cap"] == 200 - x["passed"] for x in s.values())
    assert [(k, x["shared"]) for k, x in s.items()] == [("closure", 185), ("top 3", 101), ("top 1", 178), ("all", 185)]
    one = s["top 1"]
    assert (one["cost"]["searches"], round(one["cost"]["schema_tokens"]), round(one["cost"]["search_tokens"])) == (5.2, 4508, 275)
    assert (one["closure_cost"]["searches"], round(one["closure_cost"]["schema_tokens"]),
            round(one["closure_cost"]["search_tokens"])) == (1.54, 3368, 1160)
    assert breakdown(rows, "cap")[6] == {"closure": (59, 71), "top 3": (20, 71), "top 1": (58, 71), "all": (71, 71)}
    assert breakdown(rows, "size")[201]["closure"] == (66, 70)


@pytest.mark.parametrize("stack", ["closure", "top 3", "top 1"])
def test_every_loss_is_the_cap(stack, rows):
    """The label is a guess from the log; running the lost seeds without a cap proves it."""
    lost = [r["seed"] for r in rows if r["stack"] == stack and not r["passed"]]
    assert lost and all(run_variant(replace(variant(s), cap=999), stack).passed for s in lost)


def test_cap_is_never_passed_by_a_search(rows):
    assert all(r["loaded"] <= r["cap"] for r in rows if r["stack"] != "all")


def test_search_results_are_paid_on_every_later_turn():
    r = run_control("reference")          # one search, then six more turns
    found = len(next(m["content"] for m in r.transcript if m.get("tool_name") == "find_tools")) // 4
    assert r.search_cost == found * (r.turns - 1) and run_control("all_tools").search_cost == 0


def test_a_model_that_does_nothing_is_lost_for_another_reason():
    got = evaluate(1, lambda: FakeClient([LLMResponse(content="hm"), LLMResponse(content="hm")]), "fake")
    assert {r["lost"] for r in got} == {"other"} and {r["agent"] for r in got} == {"fake"}
    assert summary(got)["all"]["shared"] == 0 and summary(got)["all"]["cost"]["searches"] == 0.0


def test_cli(tmp_path, capsys, monkeypatch):
    path = tmp_path / "runs.jsonl"
    assert cli.main(["eval", "--seeds", "3", "--record", str(path)]) == 0
    assert "lost to the cap" in capsys.readouterr().out
    lines = [json.loads(x) for x in path.read_text().splitlines()]
    assert len(lines) == 3 * len(STACKS) and lines == evaluate(3)
    assert cli.main(["eval", "--seeds", "0"]) == 2
    monkeypatch.setattr(cli, "check_ollama", lambda m: (False, "down"))
    assert cli.main(["eval", "--live"]) == 4
