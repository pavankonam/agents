import pytest

from toolbox_agent.catalog import CATALOG
from toolbox_agent.world import World


def ready():
    w = World(CATALOG)
    w.call("crm_find_customer", {"email": "maya@shop.example"}, 1)
    w.call("billing_list_charges", {"customer_id": "cus_204"}, 2)
    return w


@pytest.mark.parametrize("args", [
    {}, {"charge_id": "ch_872", "amount": "42.5", "reason": "x"}, {"charge_id": "ch_872", "amount": True, "reason": "x"},
    {"charge_id": ["ch_872"], "amount": 42.5, "reason": "x"}, {"charge_id": "ch_999", "amount": 42.5, "reason": "x"}])
def test_bad_arguments_are_v1(args):
    assert ready().call("approvals_request", args, 3)["rule"] == "V1"


def test_real_id_is_unknown_until_a_tool_returned_it():
    assert World(CATALOG).call("billing_list_charges", {"customer_id": "cus_204"}, 1)["rule"] == "V1"


def test_unknown_customer_and_wrong_sum():
    w = ready()
    assert w.call("crm_find_customer", {"email": "no@shop.example"}, 3)["rule"] == "V2"
    assert w.call("approvals_request", {"charge_id": "ch_872", "amount": 1, "reason": "x"}, 4)["rule"] == "V2"


def test_second_refund_of_a_charge_is_refused():
    w = ready()
    w.call("approvals_request", {"charge_id": "ch_872", "amount": 42.5, "reason": "x"}, 3)
    a = {"charge_id": "ch_872", "approval_id": "apr_1", "amount": 42.5}
    assert w.call("billing_create_refund", a, 4)["refund_id"] == "ref_1"
    assert w.call("billing_create_refund", a, 5)["rule"] == "V2"
    assert len(w.refunds) == 1


def test_list_refunds_shows_only_refunds_made():
    w = ready()
    assert w.call("billing_list_refunds", {"customer_id": "cus_204"}, 3) == {"refunds": []}
    w.call("approvals_request", {"charge_id": "ch_872", "amount": 42.5, "reason": "x"}, 4)
    w.call("billing_create_refund", {"charge_id": "ch_872", "approval_id": "apr_1", "amount": 42.5}, 5)
    assert w.call("billing_list_refunds", {"customer_id": "cus_204"}, 6)["refunds"][0]["refund_id"] == "ref_1"


def test_invoice_list_has_no_due_date_and_paid_cannot_be_voided():
    w = ready()
    rows = w.call("billing_list_invoices", {"customer_id": "cus_204"}, 3)["invoices"]
    assert [r["invoice_id"] for r in rows] == ["inv_287", "inv_310"] and not any("due" in r for r in rows)
    assert w.call("billing_get_invoice", {"invoice_id": "inv_310"}, 4)["due"] == "2026-12-30"
    assert w.call("billing_void_invoice", {"invoice_id": "inv_287"}, 5)["rule"] == "V2"
    assert w.call("billing_void_invoice", {"invoice_id": "inv_310"}, 6)["state"] == "void"
