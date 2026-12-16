from toolbox_agent.catalog import CATALOG, Tool, check_catalog, schema_tokens


def test_catalog_has_known_gaps_only():
    assert check_catalog(CATALOG) == [
        "docs_archive: nothing produces vault_id",
        "approvals_get: only a write issues approval_id (C7)",
        "shipping_get_label: only a write issues label_id (C7)",
        "shipping_get_claim: only a write issues claim_id (C7)",
        "stock_get_reservation: only a write issues reservation_id (C7)"]


def test_needs_skips_plain_types_and_repeats():
    assert CATALOG["billing_create_refund"].needs == ("charge_id", "approval_id")
    assert CATALOG["crm_merge_records"].needs == ("customer_id",)
    assert CATALOG["docs_search"].needs == ()


def test_check_names_bad_confirms():
    cat = {"a": Tool("a", "", write=True), "b": Tool("b", "", write=True, confirm="gone"),
           "c": Tool("c", "", write=True, confirm="a")}
    assert check_catalog(cat) == ["a: write without a confirm tool", "b: confirm tool gone does not exist",
                                  "c: confirm tool a is a write"]


def test_schema_shape_and_cost():
    s = CATALOG["billing_create_refund"].schema()["function"]["parameters"]
    assert s["properties"]["amount"]["type"] == "number"
    assert s["required"] == ["charge_id", "approval_id", "amount"]
    assert schema_tokens([]) == 0 < schema_tokens([CATALOG["docs_read"].schema()])
