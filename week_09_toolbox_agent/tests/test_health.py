import pytest

from toolbox_agent import cli
from toolbox_agent.catalog import CATALOG
from toolbox_agent.health import Health, seeded_outages
from toolbox_agent.search import close
from toolbox_agent.simulated import ARGS, follow, sweep
from toolbox_agent.toolbox import Toolbox
from toolbox_agent.world import World

FIND = {"query": "refund a charge"}
MAYA = {"email": "maya@shop.example"}


def opened(outages, **kw):
    b = Toolbox(World(CATALOG, outages), **kw)
    b.call("find_tools", FIND, 1)
    return b


def test_down_after_two_in_a_row_and_one_answer_clears_it():
    h = Health()
    h.record("x", {"rule": "O1"})
    assert not h.down
    h.record("x", {"rule": "V1"})      # never reached the service, changes nothing
    h.record("x", {"rule": "O1"})
    assert h.down == {"x"} and h.counts("x") == "2 of 2 calls failed, last 2 in a row"
    h.record("x", {"rule": "V2"})      # a refusal is an answer
    assert not h.down


def test_seeded_outages_repeat_and_vary():
    plans = [seeded_outages(CATALOG, s) for s in range(40)]
    assert plans == [seeded_outages(CATALOG, s) for s in range(40)] and len({str(p) for p in plans}) > 30
    values = {v for p in plans for v in p.values()}
    assert values == {None, 1, 2, 3}
    assert seeded_outages(CATALOG, 1, rate=1.0).keys() == CATALOG.keys()


def test_outage_has_no_effect_and_passes():
    w = World(CATALOG, {"crm_find_customer": 1})
    assert w.call("crm_find_customer", {}, 1)["rule"] == "V1"    # not counted, the service was not asked
    assert w.call("crm_find_customer", MAYA, 2)["rule"] == "O1" and not w.issued
    assert w.call("crm_find_customer", MAYA, 3) == {"customer_id": "cus_204"}


def test_working_producer_is_taken_and_the_reason_says_why():
    b = close(CATALOG, "billing_create_refund", down=frozenset({"billing_list_charges"}))
    assert b.refusal is None and "billing_list_charges" not in b.tools
    assert b.why["orders_get_payment"].endswith("(H1 billing_list_charges is not usable now)")
    assert "H1" not in str(close(CATALOG, "billing_create_refund").why)


def test_both_routes_down_keeps_the_short_one_and_refuses():
    b = close(CATALOG, "billing_create_refund", down=frozenset({"billing_list_charges", "orders_search"}))
    assert b.refusal == "H2" and b.down == ["billing_list_charges"]


def test_a_write_never_stands_in_for_a_lookup_that_is_down():
    b = close(CATALOG, "billing_void_invoice", down=frozenset({"billing_list_invoices"}))
    assert b.refusal == "H2" and "billing_create_invoice" not in b.tools


def test_confirming_read_down_refuses_the_write():
    assert close(CATALOG, "billing_create_refund", down=frozenset({"billing_get_refund"})).refusal == "H2"


@pytest.mark.parametrize("name", sorted(CATALOG))
def test_every_tool_down_alone_is_avoided_or_named(name):
    for root in CATALOG:
        b = close(CATALOG, root, down=frozenset({name}))
        assert (name in b.tools) == (name in b.down)


def test_search_refuses_names_and_loads_nothing():
    b = opened({"crm_find_customer": None})
    first, second = (b.call("crm_find_customer", MAYA, s) for s in (2, 3))
    assert "health" not in first and "find_tools" in second["health"]
    before = list(b.loaded)
    out = b.call("find_tools", FIND, 4)
    assert out["bundle"]["refused"] == "H2" and out["bundle"]["down"] == ["crm_find_customer"]
    assert "2 of 2" in out["bundle"]["health"]["crm_find_customer"] and b.loaded == before


def test_ids_already_issued_make_a_dead_producer_irrelevant():
    b = opened({})
    b.call("crm_find_customer", MAYA, 2)
    b.world.outages = {"crm_find_customer": None}
    b.call("crm_find_customer", MAYA, 3)
    b.call("crm_find_customer", MAYA, 4)
    out = b.call("find_tools", FIND, 5)["bundle"]
    assert "refused" not in out and "crm_find_customer" not in out["run_in_order"]


@pytest.mark.parametrize("kw", [{"mode": "topk"}, {"mode": "all"}, {"use_health": False}])
def test_baselines_get_no_health(kw):
    b = opened({"billing_create_refund": None}, **kw)
    b.world.issued = {"charge_id": {"ch_872"}, "approval_id": {"apr_1"}}
    for s in (2, 3, 4):
        assert "health" not in b.call("billing_create_refund", ARGS["billing_create_refund"], s)


def test_follower_needs_health_only_when_there_is_a_way_around():
    assert follow({}).passed
    gone = {"billing_list_charges": None}
    assert follow(gone).passed and not follow(gone, use_health=False).passed
    r = follow({"approvals_request": None})
    assert not r.passed and "approvals_request is down" in r.summary


def test_stopping_early_costs_runs_that_patience_would_win():
    slow = {"crm_find_customer": 3}
    assert not follow(slow).passed and follow(slow, use_health=False).passed
    assert follow(slow, last_tries=2).passed


def test_sweep_numbers_in_the_readme():
    one, four = sweep(200), sweep(200, last_tries=4)
    assert one["hit"] == four["hit"] == 129
    assert [one[k] for k in ("only_health", "only_plain")] == [10, 12]
    assert [four[k] for k in ("only_health", "only_plain")] == [10, 3]
    assert [x["failed_calls"] for x in (one["health"], one["plain"], four["health"])] == [264, 451, 418]
    assert [x["passed"] for x in (one["health"], one["plain"], four["health"])] == [67, 69, 76]


def test_cli(capsys):
    assert cli.main(["outages", "--seeds", "20"]) == 0 and "only health passed" in capsys.readouterr().out
    assert cli.main(["outages", "--seeds", "0"]) == 2 and cli.main(["outages", "--rate", "0"]) == 2
    assert cli.main(["search", "x", "--down", "nope"]) == 2
    cli.main(["search", "void an invoice", "--k", "1", "--down", "billing_list_invoices"])
    assert "REFUSED H2: billing_list_invoices down" in capsys.readouterr().out
