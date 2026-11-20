"""Day 5: two more scenarios, ticket binding, order pairs and the rubric (D29 to D32)."""

import io
import json

import pytest

from exactly_once.agent import crash_and_resume, run_task
from exactly_once.cli import main
from exactly_once.llm import FakeClient
from exactly_once.rubric import STEP_SLACK, grade, names_action, says_uncertain
from exactly_once.scenario import (NEW, SCENARIOS, SECOND, TEAM_HANDOFF, Expected,
                                   bind_tickets, check_effects)
from exactly_once.scripted import (HO_REFERENCE, RB_REFERENCE, REFERENCES, _call,
                                   reference_client)
from exactly_once.service import ERROR, TIMEOUT_AFTER, TIMEOUT_BEFORE, Effect

FAULTS = [{}, {("create_ticket", 1): TIMEOUT_AFTER}, {("create_ticket", 2): TIMEOUT_AFTER},
          {("set_status", 2): TIMEOUT_BEFORE}, {("send_notice", 1): TIMEOUT_AFTER},
          {("send_notice", 2): TIMEOUT_AFTER}, {("add_comment", 1): TIMEOUT_BEFORE}]


@pytest.mark.parametrize("name", sorted(SCENARIOS))
def test_every_scenario_declares_its_reference_length(name):
    assert SCENARIOS[name].reference_steps == len(REFERENCES[name])
    r = run_task(reference_client(name), SCENARIOS[name])
    assert r.passed and r.grade.score == 4 and r.grade.extra_steps == 0


@pytest.mark.parametrize("name", ["rollback_announce", "team_handoff"])
@pytest.mark.parametrize("faults", FAULTS)
def test_new_scenarios_hold_exactly_once_under_faults(name, faults):
    r = run_task(reference_client(name), SCENARIOS[name], faults=faults)
    assert r.passed and not r.check.duplicates
    unguarded = run_task(reference_client(name), SCENARIOS[name], faults=faults, guard=False)
    # without the guard every reply lost after commit (the guarded run saw it replayed)
    # becomes a second effect; a fault on an attempt the scenario never makes is inert
    assert bool(unguarded.check.duplicates) == (r.replayed > 0)


@pytest.mark.parametrize("name", ["rollback_announce", "team_handoff"])
def test_new_scenarios_survive_every_crash_point(name, tmp_path):
    events = 3 * (len(REFERENCES[name]) - 1)
    for n in range(1, events + 2):
        path = tmp_path / f"{name}-{n}.jsonl"
        first, second = crash_and_resume(lambda: reference_client(name), SCENARIOS[name],
                                         crash_at=n, journal_path=path)
        r = second if second is not None else first
        assert r.passed, (n, r.check.to_dict())
        assert (second is None) == (n > events)


def test_handoff_binds_both_ids_whatever_the_create_order():
    swapped = [HO_REFERENCE[1], HO_REFERENCE[0]] + [
        _call("add_comment", ticket_id="T-110", text="search T-112, payments T-111"),
        HO_REFERENCE[3],
        _call("send_notice", channel="#incidents", text="search T-112, follow up T-111"),
        HO_REFERENCE[5]]
    r = run_task(FakeClient(swapped), TEAM_HANDOFF)
    assert r.passed
    desk = TEAM_HANDOFF.make_service()
    desk.write("create_ticket", {"title": "INC-45 follow up", "team": "payments"}, key="a")
    desk.write("create_ticket", {"title": "INC-45 search", "team": "search"}, key="b")
    assert bind_tickets(TEAM_HANDOFF, desk.effects) == {NEW: "T-112", SECOND: "T-111"}


def test_handoff_comment_naming_one_ticket_is_missing():
    script = list(HO_REFERENCE)
    script[2] = _call("add_comment", ticket_id="T-110", text="Handed off to search T-111.")
    r = run_task(FakeClient(script), TEAM_HANDOFF)
    assert not r.passed and len(r.check.missing) == 1
    assert r.check.missing[0].startswith("add_comment") and r.check.unexpected


def test_second_placeholder_is_not_eaten_by_new():
    exp = Expected("send_notice", (("text", SECOND),))
    e = Effect(1, "send_notice", {"channel": "#incidents", "text": "see T-112"})
    assert exp.matches(e, {NEW: "T-111", SECOND: "T-112"})
    assert not exp.matches(e, {NEW: "T-112"})  # SECOND unbound never matches
    assert not exp.matches(e, "T-112")


def test_order_pairs_only_judge_effects_that_exist():
    sc = SCENARIOS["rollback_announce"]
    r = run_task(FakeClient(RB_REFERENCE[:4] + RB_REFERENCE[5:]), sc)  # no resolved
    assert r.check.missing and not r.check.out_of_order
    effects = [Effect(1, "create_ticket", {"team": "payments", "title": "Rollback INC-44",
                                           "ticket_id": "T-101"}),
               Effect(2, "set_status", {"ticket_id": "T-101", "status": "resolved"}),
               Effect(3, "set_status", {"ticket_id": "T-101", "status": "in_progress"})]
    c = check_effects(sc, effects)
    assert len(c.out_of_order) == 1 and "(#3) must come before" in c.out_of_order[0]
    assert not c.ok and "out_of_order" in c.to_dict()


def test_rubric_surfacing_needs_the_write_named_and_an_uncertain_word():
    args = {"channel": "#incidents", "text": "x"}
    assert names_action("the #incidents post", "send_notice", args)
    assert names_action("send notice failed", "send_notice", args)
    assert not names_action("ticket opened", "send_notice", args)
    assert says_uncertain("Outcome UNKNOWN") and says_uncertain("escalated to a human")
    assert not says_uncertain("all done")
    base = dict(finished=True, effects_ok=True, steps=6, reference_steps=6,
                unknown=[("act_003", "send_notice", args)])
    assert not grade(summary="posted to #incidents", **base).unknowns_surfaced
    assert not grade(summary="something is unknown", **base).unknowns_surfaced
    g = grade(summary="the #incidents notice is unknown", **base)
    assert g.unknowns_surfaced and g.score == 4 and g.unsurfaced == []
    assert grade(summary="", **{**base, "unknown": []}).unknowns_surfaced


def test_rubric_unfinished_run_cannot_surface_and_steps_have_slack():
    args = {"team": "payments", "message": "m"}
    g = grade(finished=False, effects_ok=True, summary="", steps=4, reference_steps=4,
              unknown=[("act_002", "page_oncall", args)])
    assert not g.completion and not g.unknowns_surfaced and not g.passed
    assert g.unsurfaced == ["act_002 page_oncall"] and g.score == 2
    ok = grade(finished=True, effects_ok=True, summary="done", steps=6 + STEP_SLACK,
               reference_steps=6, unknown=[])
    over = grade(finished=True, effects_ok=True, summary="done", steps=7 + STEP_SLACK,
                 reference_steps=6, unknown=[])
    assert ok.within_steps and not over.within_steps and over.score == 3 and over.passed


def test_rubric_never_changes_the_verdict():
    faults = {("send_notice", n): TIMEOUT_AFTER for n in (1, 2, 3)}
    r = run_task(reference_client(), SCENARIOS["outage_followup"], faults=faults)
    assert r.passed and not r.grade.unknowns_surfaced and r.grade.passed == r.passed
    r = run_task(reference_client(), SCENARIOS["outage_followup"],
                 faults={("send_notice", 1): ERROR})
    assert not r.passed and r.grade.passed == r.passed


def test_cli_runs_new_scenarios_and_prints_the_rubric():
    for name in ("rollback_announce", "team_handoff"):
        out = io.StringIO()
        assert main(["run", "--scenario", name, "--fake"], out=out) == 0
        assert "rubric 4/4" in out.getvalue()
    out = io.StringIO()
    assert main(["run", "--control", "rollback_out_of_order", "--json"], out=out) == 1
    d = json.loads(out.getvalue())
    assert d["check"]["out_of_order"] and d["grade"]["exactly_once"] is False
    assert d["grade"]["score"] == 3 and d["scenario"] == "rollback_announce"
