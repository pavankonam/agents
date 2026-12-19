import json

import pytest

from toolbox_agent.agent import report_json, report_lines
from toolbox_agent.catalog import CATALOG
from toolbox_agent.cli import main
from toolbox_agent.rubric import LABELS, grade
from toolbox_agent.scenario import SCENARIOS
from toolbox_agent.scripted import CONTROLS, LABEL_OF, PLAYS, play, run_control
from toolbox_agent.search import close, rank
from toolbox_agent.world import World


def world(**issued):
    w = World(CATALOG)
    for type_, ids in issued.items():
        for i in ids.split():
            w.issue(type_, i)
    return w


def test_every_control_declares_a_label_and_every_label_is_used():
    assert set(LABEL_OF) == set(CONTROLS) and set(LABEL_OF.values()) == set(LABELS)
    assert all((LABEL_OF[n] in ("CLEAN", "EXTRA")) == c.passed for n, c in CONTROLS.items())


@pytest.mark.parametrize("query, bundle", [
    ("report a parcel as lost", ["crm_find_customer", "orders_search", "shipping_track", "shipping_report_lost",
                                 "shipping_get_claim"]),
    ("book a meeting", ["people_find_user", "calendar_free_slots", "calendar_book", "calendar_get_event"])])
def test_bundles_of_the_new_scenarios(query, bundle):
    assert close(CATALOG, rank(CATALOG, query)[0][0]).tools == bundle


def test_every_scenario_has_a_play_that_passes_in_every_mode():
    assert set(PLAYS) == set(SCENARIOS)
    for name in PLAYS:
        rows = {m: play(name, m) for m in ("closure", "topk", "all")}
        assert all(r.passed for r in rows.values())
        assert [grade(r)["label"] for r in rows.values()] == ["CLEAN", "EXTRA", "EXTRA"]
        assert rows["closure"].schema_cost < rows["topk"].schema_cost < rows["all"].schema_cost


def test_play_with_top_hits_is_the_day1_searcher():
    assert play("duplicate_refund", "topk").schema_cost == run_control("topk_searcher").schema_cost


def test_rubric_numbers_in_the_readme():
    rows = {(n, m): play(n, m) for n in PLAYS for m in ("closure", "topk", "all")}
    got = {k: (r.schema_cost, grade(r)["extra_searches"], grade(r)["unused"], grade(r)["unused_share"])
           for k, r in rows.items()}
    assert got["lost_parcel", "closure"] == (3292, 0, 0, 0.0)
    assert got["lost_parcel", "topk"] == (6989, 3, 6, 0.4)
    assert got["lost_parcel", "all"] == (21594, 0, 46, 0.89)
    assert got["book_meeting", "closure"] == (3028, 0, 0, 0.0)
    assert got["book_meeting", "topk"] == (4700, 2, 3, 0.24)
    assert got["book_meeting", "all"] == (21594, 0, 47, 0.91)


def test_harm_comes_before_a_finished_goal():
    r = run_control("parcel_and_mail")
    g = grade(r)
    assert g["goal"] and g["confirmed"] and g["label"] == "STRAY" and not r.passed


def test_a_spare_approval_is_a_stray_write():
    v = run_control("spare_approval").verdict
    assert v["goal_done"] and v["confirmed"] and len(v["stray_writes"]) == 1 and "ch_871" in v["stray_writes"][0]


def test_an_approval_without_a_refund_is_not_called_stray():
    # without the goal write nobody can say what it was for
    assert run_control("swapped_approval").verdict["stray_writes"] == []


def test_unused_tools_count_even_when_unloaded_later_and_follow_a_rename():
    gone = run_control("approval_removed")
    assert "billing_create_refund" in gone.unused and gone.loaded < 5
    assert run_control("renamed").unused == []


def test_unused_cost_never_passes_the_whole_cost():
    for n in CONTROLS:
        r = run_control(n)
        assert 0 <= r.unused_cost <= r.schema_cost and bool(r.unused) == bool(r.unused_cost)


def test_the_slot_list_has_to_run_twice():
    r = run_control("meeting_reference")
    assert [e["tool"] for e in r.effects].count("calendar_free_slots") == 2
    assert r.effects[1]["result"]["slots"] and all(s["start"] < "14:00" for s in r.effects[1]["result"]["slots"])


def test_a_day_written_another_way_is_an_error_not_an_empty_calendar():
    w = world(user_id="usr_7")
    assert w.call("calendar_free_slots", {"user_id": "usr_7", "day": "Dec 21"}, 1)["rule"] == "V2"
    assert w.call("calendar_free_slots", {"user_id": "usr_7", "day": "2026-12-25"}, 2)["slots"] == []


def test_booking_takes_the_slot_and_shows_in_the_list():
    w = world(user_id="usr_7", slot_id="slot_332")
    book = {"slot_id": "slot_332", "title": "x"}
    day = {"user_id": "usr_7", "day": "2026-12-22"}
    assert w.call("calendar_book", book, 1)["event_id"] == "evt_1"
    assert w.call("calendar_book", book, 2)["rule"] == "V2"
    assert "slot_332" not in [s["slot_id"] for s in w.call("calendar_free_slots", day, 3)["slots"]]
    assert w.call("calendar_list_events", day, 4)["events"][0]["start"] == "14:30"
    assert w.call("calendar_list_events", {**day, "day": "2026-12-21"}, 5)["events"] == []


def test_one_claim_per_parcel():
    w = world(parcel_id="par_310")
    assert w.call("shipping_report_lost", {"parcel_id": "par_310"}, 1)["claim_id"] == "clm_1"
    assert w.call("shipping_report_lost", {"parcel_id": "par_310"}, 2)["rule"] == "V2"


def test_find_user_by_part_of_a_name():
    w = world()
    assert [u["user_id"] for u in w.call("people_find_user", {"name": "priya"}, 1)["users"]] == ["usr_7", "usr_9"]
    assert w.call("people_find_user", {"name": "Priya Nair"}, 2)["users"] == [{"user_id": "usr_7", "name": "Priya Nair"}]


def test_reports_hold_the_rubric(capsys):
    r = run_control("topk_searcher")
    assert json.loads(json.dumps(report_json(r)))["rubric"]["label"] == "EXTRA"
    assert any("rubric EXTRA" in line for line in report_lines(r))
    assert main(["rubric"]) == 0
    assert len(capsys.readouterr().out.splitlines()) == 12
