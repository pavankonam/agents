import subprocess
import sys

import pytest

from code_graph_agent.cli import main
from code_graph_agent.index import build, dangling, importers, load_repo, reindex, stale_files
from code_graph_agent.scenario import PROBE_EDITS, SCENARIOS
from code_graph_agent.tools import MODES, Workbench

EDIT = SCENARIOS["callers_after_edit"].edit


def edited(files, edit):
    path, old, new = edit
    assert files[path].count(old) == 1
    return dict(files, **{path: files[path].replace(old, new, 1)})


def key(g):
    return set(g.nodes.values()), set(g.edges), set(g.unresolved)


def bench(policy):
    files = load_repo()
    b = Workbench(build(files), files, "graph", policy)
    assert b.call("edit_file", dict(zip(("path", "old", "new"), EDIT)))["ok"]
    return b


def test_hashes_mark_edited_new_and_removed_files():
    files = load_repo()
    g = build(files)
    assert stale_files(g, files) == [] and len(g.hashes) == 10
    assert stale_files(g, edited(files, EDIT)) == ["shop/pricing.py"]
    assert stale_files(g, dict(files, **{"shop/new.py": "x = 1\n"})) == ["shop/new.py"]
    gone = dict(files)
    del gone["shop/gifts.py"]
    assert stale_files(g, gone) == ["shop/gifts.py"]


def test_importers_follow_relative_and_absolute_imports():
    g = build(load_repo())
    assert importers(g, ["shop/pricing.py"]) == ["shop/orders.py"]
    assert importers(g, ["shop/db.py"]) == ["shop/orders.py", "shop/reports.py", "tests/test_orders.py"]


@pytest.mark.parametrize("name", sorted(PROBE_EDITS))
def test_reindex_with_importers_equals_a_full_rebuild(name):
    files = load_repo()
    g, new = build(files), edited(files, PROBE_EDITS[name])
    part, done = reindex(g, new, stale_files(g, new))
    assert key(part) == key(build(new)) and stale_files(part, new) == [] and not dangling(part)
    assert len(done) < len(files)


def test_reindex_of_one_file_misses_a_rename_and_a_lost_annotation():
    files = load_repo()
    g = build(files)
    new = edited(files, PROBE_EDITS["rename_to_cents"])
    part, done = reindex(g, new, ["shop/money.py"], follow_importers=False)
    assert done == ["shop/money.py"]
    assert {(e.src, e.dst) for e in dangling(part)} == {("shop.models.Order.total", "shop.money.to_cents"),
                                                         ("shop.pricing.apply_discount", "shop.money.to_cents")}
    new = edited(files, PROBE_EDITS["unannotate_connect"])
    part, _ = reindex(g, new, ["shop/db.py"], follow_importers=False)
    extra = {(e.src, e.dst) for e in set(part.edges) - set(build(new).edges)}
    assert extra == {("shop.orders.create_order", "shop.db.Store.put"), ("shop.orders.cancel_order", "shop.db.Store.get")}


def test_a_rename_that_misses_its_callers_is_reported_missing():
    g = build(edited(load_repo(), PROBE_EDITS["rename_to_cents"]))
    gone = sorted((u.src, u.text) for u in g.unresolved if u.kind == "missing")
    assert gone == [("shop.models.Order.total", "to_cents"), ("shop.money.format_price", "to_cents"),
                    ("shop.pricing.apply_discount", "cents")]
    assert g.stats()["missing"] == 3
    why = {u.src: u.reason for u in g.unresolved if u.kind == "missing"}
    assert "names shop.money.to_cents, which the repository does not define" in why["shop.pricing.apply_discount"]
    assert "not defined, imported or bound anywhere in shop.money" in why["shop.money.format_price"]
    assert build(load_repo()).stats()["missing"] == 0     # the fixture as it is has none


def test_an_import_from_outside_the_repository_does_not_crash():
    g = build({"a.py": "from os import getcwd\n\ndef f(cb):\n    def g():\n        pass\n    g()\n    cb()\n"
               "    return getcwd()\n"})
    assert sorted(u.text for u in g.unresolved) == ["cb", "g", "getcwd"]
    assert {u.kind for u in g.unresolved} == {"untyped"}     # bound in the file or imported: never missing


def test_edit_file_rules():
    files = load_repo()
    b = Workbench(build(files), files, "graph", "reindex")
    assert b.call("edit_file", {"path": "shop/nope.py", "old": "a", "new": "b"})["rule"] == "F1"
    assert b.call("edit_file", {"path": "shop/pricing.py", "old": "cents((", "new": "x"})["rule"] == "E1"
    assert b.call("edit_file", {"path": "shop/money.py", "old": "def ", "new": "def  "})["rule"] == "E2"
    assert b.call("edit_file", {"path": "shop/pricing.py", "old": EDIT[1], "new": "return ("})["rule"] == "E3"
    assert b.files == files and b.edits == []
    out = b.call("edit_file", dict(zip(("path", "old", "new"), EDIT)))
    assert out == {"ok": True, "path": "shop/pricing.py", "line": 10}
    assert load_repo()["shop/pricing.py"] == files["shop/pricing.py"]     # the fixture on disk is never touched


def test_stale_policy_answers_from_the_old_graph():
    b = bench("stale")
    names = {c["name"] for c in b.call("callers", {"symbol": "to_cents"})["callers"]}
    assert "shop.pricing.apply_discount" in names and b.stale_answers == 1


def test_refuse_names_the_edited_file_and_only_for_answers_that_rest_on_it():
    b = bench("refuse")
    out = b.call("callers", {"symbol": "to_cents"})
    assert out["rule"] == "S1" and out["stale"] == ["shop/pricing.py"]
    assert b.call("subclasses", {"symbol": "Order"})["rule"] == "S1"           # any file may add a subclass
    assert b.call("callees", {"symbol": "create_order"})["rule"] == "S1"       # orders.py imports pricing
    assert "rule" not in b.call("callees", {"symbol": "shop.db.connect"})      # db.py rests on nothing edited
    assert b.call("find_symbol", {"name": "nope"})["rule"] == "S1"            # a new name could be anywhere


def test_reindex_rebuilds_once_and_answers_from_the_new_text():
    b = bench("reindex")
    out = b.call("callers", {"symbol": "to_cents"})
    assert {c["name"] for c in out["callers"]} == SCENARIOS["callers_after_edit"].expected
    assert out["reindexed"] == ["shop/orders.py", "shop/pricing.py"]
    assert "reindexed" not in b.call("callers", {"symbol": "to_cents"}) and len(b.reindexed) == 1


def test_no_policy_means_no_edit_tool_and_day_2_costs():
    files = load_repo()
    b = Workbench(build(files), files, "graph")
    assert b.call("edit_file", {"path": "a", "old": "b", "new": "c"})["rule"] == "T1"
    assert len(b.schemas()) == len(MODES["graph"]) == 8
    assert len(Workbench(b.graph, files, "graph", "stale").schemas()) == 9
    with pytest.raises(ValueError):
        Workbench(b.graph, files, "graph", "trust")


def test_the_edited_fixture_still_passes_its_own_test(tmp_path):
    for path, src in edited(load_repo(), EDIT).items():
        (tmp_path / path).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / path).write_text(src)
    code = ("from tests.test_orders import test_create_then_cancel as a, test_dynamic_dispatch as b; a(); b(); "
            "from shop.pricing import apply_discount; from shop.models import Order; "
            "assert apply_discount(Order([('pen', 2.5)]), 'VIP') == 200")
    res = subprocess.run([sys.executable, "-B", "-c", code], cwd=tmp_path, capture_output=True, text=True)
    assert res.returncode == 0, res.stderr


def test_stale_command(capsys):
    assert main(["stale"]) == 0
    out = capsys.readouterr().out
    assert "stale    WRONG" in out and "refuse   S1" in out and "reindex  right" in out
    assert "rename_to_cents    reindex that file only: 1 file, differs from a full rebuild, 2 dangling edges" in out
