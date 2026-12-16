import pytest

from toolbox_agent.catalog import CATALOG
from toolbox_agent.toolbox import Toolbox
from toolbox_agent.world import World


def box(**kw):
    return Toolbox(World(CATALOG), **kw)


def names(b):
    return [s["function"]["name"] for s in b.schemas()]


def test_starts_with_search_and_finish_only():
    assert names(box()) == ["find_tools", "finish"]
    assert names(box(mode="all"))[0] == "finish" and "find_tools" not in names(box(mode="all"))


def test_bad_mode():
    with pytest.raises(ValueError):
        box(mode="magic")


def test_only_best_hit_is_loaded():
    b = box()
    out = b.call("find_tools", {"query": "refund a charge"}, 1)
    assert len(b.loaded) == 5 and out["also_found"] == ["billing_get_refund", "billing_list_refunds"]
    assert out["bundle"]["writes"] == ["approvals_request", "billing_create_refund"]


def test_incomplete_bundle_is_not_loaded():
    b = box()
    out = b.call("find_tools", {"query": "archive document records vault"}, 1)
    assert out["bundle"]["refused"] == "C4" and out["bundle"]["missing"] == ["vault_id"] and b.loaded == []


def test_cap_refuses_whole_and_counts_loaded_once():
    assert box(max_loaded=4).call("find_tools", {"query": "refund a charge"}, 1)["bundle"]["refused"] == "C3"
    b = box(max_loaded=5)
    b.call("find_tools", {"query": "refund a charge"}, 1)
    again = b.call("find_tools", {"query": "refund a charge"}, 2)
    assert again["loaded"] == [] and "refused" not in again["bundle"]


def test_topk_respects_cap():
    b = box(mode="topk", max_loaded=2)
    b.call("find_tools", {"query": "refund a charge"}, 1)
    assert len(b.loaded) == 2


def test_no_match_and_odd_arguments():
    b = box()
    assert b.call("find_tools", {"query": None}, 1)["rule"] == "R1"
    assert b.call("find_tools", "x", 1)["rule"] == "R1"
    assert b.call("find_tools", {"query": "refund a charge", "have": "approval_id"}, 1)["loaded"]


def test_have_needs_an_issued_id():
    b = box()
    out = b.call("find_tools", {"query": "refund a charge", "have": ["approval_id", 7]}, 1)
    assert out["ignored_have"]["types"] == ["approval_id", 7] and "approvals_request" in out["loaded"]


def test_unloaded_tool_never_reaches_the_world():
    b = box()
    assert b.call("crm_find_customer", {"email": "maya@shop.example"}, 1)["rule"] == "L1"
    assert b.world.effects == []


@pytest.mark.parametrize("flag", [True, "true", "True", 1, "yes"])
@pytest.mark.parametrize("mode", ["closure", "topk"])
def test_read_only_search_loads_no_write(flag, mode):
    b = box(mode=mode)
    b.call("find_tools", {"query": "invoice for a customer", "read_only": flag}, 1)
    assert b.loaded and not any(CATALOG[n].write for n in b.loaded)


@pytest.mark.parametrize("flag", [False, None, "false", "False", "no", 0, ""])
def test_clear_no_is_not_read_only(flag):
    b = box()
    b.call("find_tools", {"query": "invoice for a customer", "read_only": flag}, 1)
    assert "billing_create_invoice" in b.loaded


def test_read_only_wins_over_the_day1_rules():
    b = box(read_first=False)
    b.call("find_tools", {"query": "read one invoice", "read_only": True}, 1)
    assert "billing_list_invoices" in b.loaded and "billing_create_invoice" not in b.loaded


def test_write_only_type_is_refused_by_name():
    b = box()
    row = b.call("find_tools", {"query": "read one shipping label"}, 1)["bundle"]
    assert row["refused"] == "C7" and row["only_issued_by_writes"] == {"label_id": ["shipping_create_label"]}
    assert b.loaded == []


def test_id_issued_in_this_run_is_not_refused_as_write_only():
    b = box()
    q = {"query": "who signed off an approval"}
    assert b.call("find_tools", q, 1)["bundle"]["refused"] == "C7"
    b.world.issue("approval_id", "apr_1")
    out = b.call("find_tools", q, 2)
    assert out["loaded"] == ["approvals_get"] and "refused" not in out["bundle"]
