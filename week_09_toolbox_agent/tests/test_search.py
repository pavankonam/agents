import pytest

from toolbox_agent.catalog import CATALOG, Tool
from toolbox_agent.search import close, rank, words

WRITE_ONLY = {"approvals_get", "shipping_get_label", "shipping_get_claim", "stock_get_reservation"}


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
    assert b.refusal == ("C4" if name == "docs_archive" else "C7" if name in WRITE_ONLY else None)


@pytest.mark.parametrize("name", sorted(n for n, t in CATALOG.items() if not t.write))
def test_a_read_never_brings_a_write(name):
    assert not any(CATALOG[t].write for t in close(CATALOG, name).tools)


def test_day1_rules_brought_writes_for_five_reads():
    dragged = {n for n, t in CATALOG.items() if not t.write
               and any(CATALOG[x].write for x in close(CATALOG, n, read_first=False).tools)}
    assert dragged == WRITE_ONLY | {"billing_get_invoice"}


def test_a_write_takes_the_lookup_before_a_second_write():
    assert "billing_create_invoice" in close(CATALOG, "billing_void_invoice", read_first=False).tools
    assert close(CATALOG, "billing_void_invoice").tools == [
        "crm_find_customer", "billing_list_invoices", "billing_void_invoice", "billing_get_invoice"]


def test_refusal_names_the_writes_and_a_held_id_lifts_it():
    b = close(CATALOG, "shipping_get_label")
    assert b.only_writes == {"label_id": ["shipping_create_label"]}
    assert close(CATALOG, "shipping_get_label", frozenset({"label_id"})).complete


def test_c4_wins_when_one_type_has_no_producer_at_all():
    cat = {"goal": Tool("goal", "", (("a", "aid"), ("b", "bid"))), "mk": Tool("mk", "", (), ("aid",), True)}
    b = close(cat, "goal")
    assert b.refusal == "C4" and b.missing == ["aid", "bid"] and b.only_writes == {"aid": ["mk"]}


def test_write_is_used_when_the_lookup_cannot_be_completed():
    cat = {"goal": Tool("goal", "", (("x", "xid"),), (), True),
           "look": Tool("look", "", (("v", "nobody_id"),), ("xid",)), "make": Tool("make", "", (), ("xid",), True)}
    assert close(cat, "goal").tools == ["make", "goal"]


def test_confirm_step_may_not_bring_a_write():
    cat = {"goal": Tool("goal", "", (), (), True, "proof"), "proof": Tool("proof", "", (("x", "xid"),)),
           "make": Tool("make", "", (), ("xid",), True)}
    assert close(cat, "goal").refusal == "C7"


def test_read_only_rank_drops_writes_and_keeps_scores():
    every = dict(rank(CATALOG, "invoice for a customer", k=50))
    hits = rank(CATALOG, "invoice for a customer", k=50, read_only=True)
    assert hits[0][0] == "billing_list_invoices"
    assert dict(hits) == {n: s for n, s in every.items() if not CATALOG[n].write}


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
