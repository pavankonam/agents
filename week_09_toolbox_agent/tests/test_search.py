import pytest

from toolbox_agent.catalog import CATALOG, Tool
from toolbox_agent.search import close, rank, words


def test_words_drop_stop_words_and_plurals():
    assert words("List the charges of an address") == ["list", "charge", "address"]


def test_rank_is_deterministic_and_bounded():
    hits = rank(CATALOG, "refund a charge")
    assert hits[0][0] == "billing_create_refund" and len(hits) == 3
    assert hits == rank(dict(reversed(CATALOG.items())), "refund a charge")


@pytest.mark.parametrize("q", ["", "the of a", "zzz"])
def test_no_terms_no_hits(q):
    assert rank(CATALOG, q) == []


def test_empty_catalog():
    assert rank({}, "refund") == []


def test_refund_bundle_is_complete_and_ordered():
    b = close(CATALOG, "billing_create_refund")
    assert b.complete and b.tools == ["crm_find_customer", "billing_list_charges", "approvals_request",
                                      "billing_create_refund", "billing_get_refund"]
    assert b.why["approvals_request"].startswith("C1") and b.why["billing_get_refund"].startswith("C2")


def test_have_prunes_producers():
    assert close(CATALOG, "billing_create_refund", frozenset({"charge_id", "approval_id"})).tools == [
        "billing_create_refund", "billing_get_refund"]


@pytest.mark.parametrize("name", sorted(CATALOG))
def test_every_bundle_can_be_run_in_its_order(name):
    b = close(CATALOG, name)
    made = set()
    for t in b.tools:
        assert set(CATALOG[t].needs) - made <= set(b.missing)
        made |= set(CATALOG[t].produces)
    assert len(b.tools) == len(set(b.tools)) and set(b.why) == set(b.tools)
    assert not CATALOG[name].confirm or CATALOG[name].confirm in b.tools
    assert b.complete == (name != "docs_archive")


def test_cycle_is_reported_missing_not_looped():
    cat = {"a": Tool("a", "", (("x", "bid"),), ("aid",)), "b": Tool("b", "", (("x", "aid"),), ("bid",))}
    b = close(cat, "a")
    assert not b.complete and b.missing == ["aid"]


def test_shortest_complete_producer_wins():
    cat = {"goal": Tool("goal", "", (("x", "xid"),)),
           "a_broken": Tool("a_broken", "", (("v", "nobody_id"),), ("xid",)),
           "b_long": Tool("b_long", "", (("y", "yid"),), ("xid",)), "y": Tool("y", "", (), ("yid",)),
           "c_short": Tool("c_short", "", (), ("xid",))}
    assert close(cat, "goal").tools == ["c_short", "goal"]
    del cat["c_short"]
    assert close(cat, "goal").tools == ["y", "b_long", "goal"]
