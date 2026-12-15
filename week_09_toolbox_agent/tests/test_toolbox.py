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
    assert len(b.loaded) == 5 and out["also_found"] == ["billing_get_refund", "billing_refund_report"]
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
