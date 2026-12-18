import pytest

from toolbox_agent import cli
from toolbox_agent.catalog import CATALOG
from toolbox_agent.changes import Change, apply_change, diff, parse_change
from toolbox_agent.search import close
from toolbox_agent.simulated import drift, drift_grid, follow
from toolbox_agent.toolbox import Toolbox
from toolbox_agent.world import World

MAYA = {"email": "maya@shop.example"}
CUS = {"customer_id": "cus_204"}


def opened(*changes, queries=("refund a charge",), **kw):
    """A toolbox that has searched; the changes are in the world but the host has not looked yet."""
    b = Toolbox(World(CATALOG, changes=tuple(map(parse_change, changes))), **kw)
    for q in queries:
        b.call("find_tools", {"query": q}, 1)
    b.world.advance(99)
    return b


def after(*changes):
    cat = CATALOG
    for c in changes:
        cat = apply_change(cat, parse_change(c))
    return cat


def test_apply_leaves_the_old_catalog_alone_and_follows_confirm():
    new = after("rename:billing_get_refund:refund_status@1")
    assert "billing_get_refund" in CATALOG and "refund_status" not in CATALOG
    assert new["billing_create_refund"].confirm == "refund_status" and len(new) == len(CATALOG)
    assert new["refund_status"].name == "refund_status"


@pytest.mark.parametrize("text", ["rename:a:b", "nope:a:b@1", "rename:a@1", "remove:a:b@1", "param:a:b@1",
                                  "param:a:b:@1", "rename::b@1", "rename:a:b@x"])
def test_bad_change_text(text):
    with pytest.raises(ValueError):
        parse_change(text)


@pytest.mark.parametrize("c", [Change(1, "remove", "nope"), Change(1, "rename", "orders_get", "orders_search"),
                               Change(1, "param", "orders_get", "order_id:text"), Change(1, "x", "orders_get", "y")])
def test_changes_that_cannot_apply(c):
    with pytest.raises(ValueError):
        apply_change(CATALOG, c)


def test_diff_kinds():
    d = diff(CATALOG, after("rename:orders_get:order_read@1", "param:mail_send:language:text@1",
                            "remove:docs_read@1", "describe:crm_get_profile:Profile@1"))
    assert d.gone == {"orders_get", "docs_read"} and d.renamed == {"orders_get": "order_read"}
    assert d.reshaped == {"mail_send"} and "crm_get_profile" not in d.touched
    # tools confirmed by a renamed read are touched, but an old call to them is still right
    assert "orders_cancel" in d.changed and "docs_archive" not in d.changed


def test_a_rename_with_new_words_is_not_guessed():
    d = diff(CATALOG, after("rename:orders_get:order_read@1", "describe:order_read:Something else@1"))
    assert "orders_get" in d.gone and not d.renamed


def test_two_equal_candidates_are_not_guessed():
    new = after("rename:orders_get:order_read@1")
    new = {**new, "order_view": new["order_read"]}
    assert not diff(CATALOG, new).renamed


def test_unrelated_change_is_silent_and_keeps_the_bundle():
    b = opened("rename:calendar_book:calendar_reserve@2", "remove:docs_read@2")
    was = dict(b.bundles)
    assert "catalog_changed" not in b.call("crm_find_customer", MAYA, 2)
    assert b.bundles == was and "calendar_reserve" in b.catalog


def test_only_the_touched_bundle_is_rebuilt():
    b = opened("param:calendar_book:room:text@2", queries=("refund a charge", "book a meeting in a free slot"))
    refund = b.bundles["billing_create_refund"]
    note = b.call("crm_find_customer", MAYA, 2)["catalog_changed"]
    assert [r["for"] for r in note["bundles"]] == ["calendar_book"] and note["rules"] == ["K1"]
    assert b.bundles["billing_create_refund"] is refund


def test_old_call_is_not_sent_until_the_model_saw_the_new_schema():
    b = opened("param:crm_find_customer:region:text@2")
    first = b.call("crm_find_customer", MAYA, 2)
    assert first["rule"] == "K3" and first["catalog_changed"]["new_parameters"] == ["crm_find_customer"]
    assert b.call("crm_find_customer", MAYA, 3)["rule"] == "K3" and not b.world.effects
    b.turn()
    assert b.call("crm_find_customer", {**MAYA, "region": "eu"}, 4) == {"customer_id": "cus_204"}


def test_rebuild_asks_only_for_what_is_left():
    b = Toolbox(World(CATALOG, changes=(parse_change("rename:billing_list_charges:payments@4"),)))
    for s, (n, a) in enumerate([("find_tools", {"query": "refund a charge"}), ("crm_find_customer", MAYA),
                                ("billing_list_charges", CUS)], 1):
        b.call(n, a, s)
    b.world.advance(4)
    row = b.call("approvals_request", {"charge_id": "ch_872", "amount": 42.5, "reason": "x"}, 4)["catalog_changed"]["bundles"][0]
    # the charge id was issued, so neither the renamed tool nor the customer lookup is needed again
    assert row["run_in_order"] == ["approvals_request", "billing_create_refund", "billing_get_refund"]


def test_removed_producer_is_replaced_by_the_other_route():
    b = opened("remove:billing_list_charges@2")
    row = b.call("crm_find_customer", MAYA, 2)["catalog_changed"]["bundles"][0]
    assert "orders_get_payment" in row["run_in_order"] and "orders_get_payment" in b.loaded


def test_write_whose_confirming_read_is_gone_is_refused_and_unloaded():
    assert close(after("remove:billing_get_refund@1"), "billing_create_refund").refusal == "C4"
    b = opened("remove:billing_get_refund@2")
    note = b.call("crm_find_customer", MAYA, 2)["catalog_changed"]
    assert note["rules"] == ["K2"] and note["bundles"][0]["missing"] == ["billing_get_refund"]
    assert "billing_create_refund" not in b.loaded and "billing_list_charges" in b.loaded


def test_refund_is_not_sent_when_its_confirming_read_has_just_gone():
    """Removed at the very step of the refund: rebuild holds the money back, refresh does not."""
    change = (parse_change("remove:billing_get_refund@5"),)
    held, sent = (follow({}, changes=change, sync=s) for s in ("rebuild", "refresh"))
    assert not held.verdict["goal_done"] and held.rules == ["L1", "K2"]
    assert sent.verdict["goal_done"] and not sent.verdict["confirmed"]


def test_rebuild_with_a_tool_down_keeps_the_hit_loaded():
    b = Toolbox(World(CATALOG, {"crm_find_customer": None}, (parse_change("param:billing_create_refund:note:text@4"),)))
    b.call("find_tools", {"query": "refund a charge"}, 1)
    b.call("crm_find_customer", MAYA, 2), b.call("crm_find_customer", MAYA, 3)
    b.world.advance(4)
    note = b.call("crm_find_customer", MAYA, 4)["catalog_changed"]
    assert note["bundles"][0]["refused"] == "H2" and note["rules"] == ["K2"]
    assert "billing_create_refund" in b.loaded


def test_producer_renamed_and_reworded_is_found_again_by_type():
    b = opened("rename:billing_list_charges:payments@2", "describe:payments:Money taken@2")
    note = b.call("crm_find_customer", MAYA, 2)["catalog_changed"]
    assert note["renamed"] == {} and note["rules"] == ["K1"] and "payments" in b.loaded


def test_renamed_tool_that_already_ran_is_reported_without_a_rebuild():
    b = opened("param:billing_create_refund:note:text@2")
    b.world.advance(2)
    b.call("crm_find_customer", MAYA, 2)
    b.call("billing_list_charges", CUS, 3)
    b.world.catalog = apply_change(b.world.catalog, parse_change("param:approvals_request:note:text@4"))
    b.call("billing_list_charges", CUS, 4)      # this rebuild leaves the customer lookup out: its id is held
    assert "crm_find_customer" not in b.bundles["billing_create_refund"]["tools"]
    b.world.catalog = apply_change(b.world.catalog, parse_change("rename:crm_find_customer:find@5"))
    note = b.call("billing_list_charges", CUS, 5)["catalog_changed"]
    assert note["bundles"] == [] and note["gone"] == ["crm_find_customer"] and note["renamed"] == {"crm_find_customer": "find"}
    assert "find" not in b.loaded


def test_root_removed():
    b = opened("remove:billing_create_refund@2")
    row = b.call("crm_find_customer", MAYA, 2)["catalog_changed"]["bundles"][0]
    assert row["refused"] == "C4" and not b.bundles


def test_rebuild_respects_the_cap():
    b = opened("param:billing_create_refund:ticket_id:ticket_id@2", max_loaded=5)
    row = b.call("crm_find_customer", MAYA, 2)["catalog_changed"]["bundles"][0]
    assert row["refused"] == "C3" and "tickets_search" not in b.loaded


def test_baselines_refresh_and_stale_does_nothing():
    b = opened("rename:crm_find_customer:find_customer@2", mode="all")
    assert "bundles" not in b.call("crm_find_customer", MAYA, 2)["catalog_changed"] and "find_customer" in b.loaded
    b = opened("rename:crm_find_customer:find_customer@2", sync="stale")
    assert b.call("crm_find_customer", MAYA, 2)["rule"] == "V1" and "crm_find_customer" in b.loaded
    for kw in ({"mode": "topk", "sync": "rebuild"}, {"sync": "x"}):
        with pytest.raises(ValueError):
            Toolbox(World(CATALOG), **kw)


def test_service_keeps_its_identity_through_two_renames():
    w = World(CATALOG, {"crm_find_customer": 1},
              tuple(map(parse_change, ["rename:crm_find_customer:a@1", "rename:a:b@2"])))
    w.advance(2)
    assert w.version == 3 and w.call("b", MAYA, 2)["rule"] == "O1" and w.call("b", MAYA, 3) == CUS


@pytest.mark.parametrize("kind,change", drift_grid())
def test_rebuild_never_repeats_a_write_and_never_calls_blind(kind, change):
    r = follow({}, changes=(change,))
    writes = [e["service"] for e in r.effects if e["ok"] and e["write"]]
    assert len(writes) == len(set(writes)) and "V1" not in r.rules and r.searches == 1
    # a run only fails when something was withdrawn that nothing else can do
    assert r.passed or (kind == "remove" and "K2" in r.rules)


def test_drift_numbers_in_the_readme():
    d = drift()
    cols = ("passed", "searches", "refused_calls", "steps", "unconfirmed", "schema_tokens")
    got = {s: [sum(x[c] for x in kinds.values()) for c in cols] for s, kinds in d.items()}
    assert got == EXPECTED
    assert [d[s]["remove"]["passed"] for s in d] == [17, 17, 15]


EXPECTED = {   # passed, searches, refused calls, steps, unconfirmed refunds, schema tokens
    "rebuild": [107, 120, 21, 841, 1, 462363],
    "refresh": [107, 174, 58, 946, 5, 520239],
    "stale": [60, 240, 180, 1000, 20, 554880],
}


def test_cli(capsys):
    assert cli.main(["drift"]) == 0 and "refunds never confirmed" in capsys.readouterr().out
    assert cli.main(["run", "--change", "rename:nope:x@2"]) == 2
    assert cli.main(["run", "--change", "garbage"]) == 2
    assert cli.main(["run", "--mode", "topk", "--sync", "rebuild"]) == 2
