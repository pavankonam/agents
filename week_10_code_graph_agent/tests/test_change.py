"""Day 4: a rename checked on the repository (D17, D18)."""

from code_graph_agent.agent import run_scenario
from code_graph_agent.change import Rename, run_fixture_tests
from code_graph_agent.cli import main
from code_graph_agent.index import build, load_repo, reindex, stale_files
from code_graph_agent.scenario import SCENARIOS
from code_graph_agent.scripted import _R, run_control
from code_graph_agent.tools import Workbench

RENAME = SCENARIOS["rename_to_cents"].change


def apply(files, idx):
    out = dict(files)
    for i in idx:
        p, o, n = _R[i]
        assert out[p].count(o) == 1
        out[p] = out[p].replace(o, n, 1)
    return out


def test_references_lists_definition_imports_and_calls_with_their_text():
    files = load_repo()
    out = Workbench(build(files), files, "graph", "reindex", change=True).call("references", {"symbol": "to_cents"})
    assert out["definition"] == {"at": "shop/money.py:4", "text": "def to_cents(amount):"}
    assert [(i["at"], i.get("alias")) for i in out["imports"]] == [("shop/models.py:3", None),
                                                                     ("shop/pricing.py:3", "cents")]
    calls = {c["name"]: c for c in out["calls"]}
    assert set(calls) == {"shop.models.Order.total", "shop.money.format_price", "shop.pricing.apply_discount"}
    assert calls["shop.pricing.apply_discount"]["through_alias"] == "cents"
    assert "through_alias" not in calls["shop.models.Order.total"]


def test_references_of_a_class_include_its_subclass_lines_and_modules_are_g3():
    files = load_repo()
    b = Workbench(build(files), files, "graph", "reindex", change=True)
    out = b.call("references", {"symbol": "shop.models.RushOrder"})
    kinds = {(c["name"], c.get("kind")) for c in out["calls"]}
    assert ("shop.gifts.GiftOrder", "inherits") in kinds
    assert b.call("references", {"symbol": "shop.money"})["rule"] == "G3"


def test_references_only_for_change_tasks_so_earlier_costs_stay():
    files = load_repo()
    g = build(files)
    assert "references" not in Workbench(g, files, "graph", "reindex").tools
    assert "references" not in Workbench(g, files, "files", "reindex", change=True).tools
    assert Workbench(g, files, "graph", "reindex").call("references", {"symbol": "to_cents"})["rule"] == "T1"


def test_a_full_rename_passes_and_leaves_no_old_name():
    files = load_repo()
    res = RENAME.check(files, apply(files, range(5)))
    assert res["passed"] and res["tests_pass"] and res["old_gone"] and res["new_defined"]
    assert res["lost_callers"] == [] and res["new_sites"] == [] and res["leftover_text"] == []


def test_missing_the_call_in_order_total_passes_the_tests_but_not_the_index():
    files = load_repo()
    res = RENAME.check(files, apply(files, (0, 1, 2, 4)))
    assert res["tests_pass"] and not res["passed"]
    assert res["lost_callers"] == ["shop.models.Order.total"]
    assert [(s["src"], s["kind"]) for s in res["new_sites"]] == [("shop.models.Order.total", "missing")]
    assert res["leftover_text"] == ["shop/models.py:14: return to_cents(self.subtotal())"]


def test_renaming_the_calls_without_the_imports_fails_to_import():
    files = load_repo()
    res = RENAME.check(files, apply(files, (0, 1, 3)))
    assert not res["tests_pass"] and "cannot import name 'to_cents'" in res["test_error"]
    assert "<repo>" in res["test_error"] and "tmp" not in res["test_error"]
    assert res["lost_callers"] == ["shop.models.Order.total", "shop.pricing.apply_discount"]


def test_an_untouched_repository_fails_the_rename():
    files = load_repo()
    res = RENAME.check(files, files)
    assert res["tests_pass"] and not res["old_gone"] and not res["new_defined"] and not res["passed"]


def test_fixture_runner_reports_a_failing_test():
    files = load_repo()
    broken = dict(files, **{"shop/money.py": files["shop/money.py"].replace("* 100", "* 10", 1)})
    ok, err = run_fixture_tests(broken)
    assert not ok and "AssertionError" in err
    assert run_fixture_tests(files) == (True, "")


def test_rename_of_a_method_keeps_callers_through_self():
    files = load_repo()
    r = Rename("shop.models.Order.subtotal", "net")
    after = dict(files)
    after["shop/models.py"] = files["shop/models.py"].replace("def subtotal(", "def net(").replace(
        "self.subtotal()", "self.net()")
    res = r.check(files, after)
    # apply_discount calls order.subtotal() on an untyped parameter: not an edge before or after,
    # so the index cannot see the break; the fixture test does (create_order calls apply_discount)
    assert not res["tests_pass"] and res["lost_callers"] == [] and not res["passed"]


def test_reindex_keeps_import_sites_equal_to_a_full_rebuild():
    files = load_repo()
    g = build(files)
    after = apply(files, range(5))
    part, _ = reindex(g, after, stale_files(g, after))
    assert set(part.imports) == set(build(after).imports)


def test_change_controls_and_cost():
    runs = {n: run_control(n) for n in ("graph_rename", "files_rename", "rename_ambiguous_edit")}
    assert all(r.passed for r in runs.values())
    assert runs["rename_ambiguous_edit"].rules == ["E2"]
    # on a rename one grep shows every line to change, so files are cheaper here (D19)
    assert runs["files_rename"].context_tokens < runs["graph_rename"].context_tokens


def test_change_task_answer_is_reported_not_graded():
    from code_graph_agent.llm import FakeClient, LLMResponse, ToolCall
    turns = [[("edit_file", {"path": p, "old": o, "new": n}) for p, o, n in _R],
             [("finish", {"answer": ["nonsense.name"], "summary": "renamed"})]]
    client = FakeClient([LLMResponse(tool_calls=[ToolCall(n, a) for n, a in t]) for t in turns])
    r = run_scenario(client, SCENARIOS["rename_to_cents"], mode="files")
    assert r.passed and r.policy == "reindex" and r.verdict["given"] == ["nonsense.name"]


def test_run_control_prints_the_change_line(capsys):
    assert main(["run", "--control", "files_rename_tests_pass"]) == 1
    out = capsys.readouterr().out
    assert "change: tests pass" in out and "lost callers ['shop.models.Order.total']" in out
