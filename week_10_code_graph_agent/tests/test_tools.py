import pytest

from code_graph_agent.index import build, load_repo
from code_graph_agent.tools import MODES, Workbench, resolve_symbol


@pytest.fixture
def bench():
    files = load_repo()
    return Workbench(build(files), files, "graph")


def test_suffix_match_on_dot_boundary(bench):
    node, err = resolve_symbol(bench.graph, "Order.total")
    assert err is None and node.qname == "shop.models.Order.total"   # not RushOrder.total


def test_unknown_symbol_suggests(bench):
    out = bench.call("callers", {"symbol": "to_cent"})
    assert out["rule"] == "G1" and "shop.money.to_cents" in out["did_you_mean"]


def test_ambiguous_symbol_lists_candidates(bench):
    out = bench.call("callees", {"symbol": "total"})
    assert out["rule"] == "G2"
    assert out["candidates"] == ["shop.models.Order.total", "shop.models.RushOrder.total"]


def test_callers_name_the_site(bench):
    out = bench.call("callers", {"symbol": "shop.money.to_cents"})
    sites = {c["name"]: c["at"] for c in out["callers"]}
    assert sites["shop.pricing.apply_discount"] == "shop/pricing.py:10"


def test_depth_is_clamped_and_bad_depth_is_one(bench):
    assert all(c["depth"] == 1 for c in bench.call("callers", {"symbol": "connect", "depth": "x"})["callers"])
    deep = bench.call("callers", {"symbol": "connect", "depth": 99})["callers"]
    assert len(deep) == 6 and max(c["depth"] for c in deep) == 2   # the test calls create_order itself


def test_method_callers_warn_about_untyped_sites(bench):
    out = bench.call("callers", {"symbol": "shop.db.Store.put"})
    assert out["callers"] == [] and out["unresolved_same_name"] == 1


def test_callees_show_unresolved(bench):
    out = bench.call("callees", {"symbol": "shop.orders.create_order"})
    assert "store.put" in out["unresolved"]


def test_subclasses_of_function_is_refused(bench):
    assert bench.call("subclasses", {"symbol": "shop.money.to_cents"})["rule"] == "G3"


def test_grep_and_read(bench):
    assert bench.call("grep", {"pattern": "("})["rule"] == "F2"
    m = bench.call("grep", {"pattern": r"to_cents"})["matches"]
    assert "shop/pricing.py:3: from .money import to_cents as cents" in m
    assert bench.call("read_file", {"path": "shop/nope.py"})["rule"] == "F1"
    assert bench.call("read_file", {"path": "./shop/money.py"})["text"].startswith("  1 ")


def test_files_mode_has_no_graph_tools():
    files = load_repo()
    b = Workbench(build(files), files, "files")
    assert b.call("callers", {"symbol": "connect"})["rule"] == "T1"
    assert set(MODES["files"]) == {"list_files", "grep", "read_file", "finish"}
    assert b.schema_tokens() < Workbench(b.graph, files, "graph").schema_tokens()


def test_finish_accepts_text(bench):
    bench.call("finish", {"answer": "a, b\nc"})
    assert bench.finished["answer"] == ["a", "b", "c"]


def test_unknown_args_are_dropped(bench):
    assert bench.call("find_symbol", {"name": "connect", "bogus": 1})["name"] == "shop.db.connect"


def test_result_tokens_accumulate(bench):
    bench.call("list_files", {})
    bench.call("find_symbol", {"name": "connect"})
    assert bench.result_tokens == sum(e["tokens"] for e in bench.log) > 0
