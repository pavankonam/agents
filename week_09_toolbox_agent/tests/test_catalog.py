from toolbox_agent.catalog import CATALOG, Tool, check_catalog, schema_tokens


def test_catalog_has_one_known_gap():
    assert check_catalog(CATALOG) == ["docs_archive: nothing produces vault_id"]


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
