"""Day 5: the grep-first agent, host hints and the rubric (D20, D21)."""

from code_graph_agent.agent import report_lines
from code_graph_agent.index import build, enclosing, load_repo
from code_graph_agent.rubric import LABELS
from code_graph_agent.scripted import run_control
from code_graph_agent.sim import ADOPTION_SCENARIOS, SETUPS, run_adoption
from code_graph_agent.tools import Workbench


def _bench(mode="graph", hints=True, **kw):
    files = load_repo()
    return Workbench(build(files), files, mode, hints=hints, **kw)


def test_hint_names_the_symbol_the_tool_and_the_alias():
    out = _bench().call("grep", {"pattern": r"\bto_cents\b"})
    (s,) = out["hint"]["symbols"]
    assert s["name"] == "shop.money.to_cents" and s["try"] == ["callers"]
    assert s["text_search_misses"] == ["shop/pricing.py imports it as cents"]
    assert len(out["matches"]) == 5      # the matches are unchanged, the hint is added


def test_hint_for_a_class_names_the_indirect_subclass():
    (s,) = _bench().call("grep", {"pattern": r"^class \w+\(.*\bOrder\b"})["hint"]["symbols"]
    assert s["try"] == ["subclasses", "callers"]
    assert s["text_search_misses"] == ["shop.gifts.GiftOrder inherits it through another class"]


def test_untyped_receiver_is_a_graph_blind_spot_not_a_text_miss():
    (s,) = _bench().call("grep", {"pattern": r"\bsubtotal\b"})["hint"]["symbols"]
    assert "text_search_misses" not in s
    assert s["graph_lists_as_possible"] == ["shop/pricing.py:10 order.subtotal"]


def test_hint_lists_every_symbol_of_a_shared_name_and_skips_plain_patterns():
    b = _bench()
    names = [s["name"] for s in b.call("grep", {"pattern": "total"})["hint"]["symbols"]]
    assert names == ["shop.models.Order.total", "shop.models.RushOrder.total"]
    assert "hint" not in b.call("grep", {"pattern": "class "})
    assert b.hinted == 1


def test_no_hint_without_the_flag_or_in_files_mode():
    assert "hint" not in _bench(hints=False).call("grep", {"pattern": "to_cents"})
    assert "hint" not in _bench(mode="files").call("grep", {"pattern": "to_cents"})


def test_change_task_hint_suggests_references():
    (s,) = _bench(policy="reindex", change=True).call("grep", {"pattern": "to_cents"})["hint"]["symbols"]
    assert s["try"] == ["callers", "references"]


def test_enclosing_names_the_innermost_function():
    files = load_repo()
    src = files["shop/pricing.py"]
    line = next(i for i, l in enumerate(src.splitlines(), 1) if "order.subtotal()" in l)
    assert enclosing(src, "shop/pricing.py", line) == "shop.pricing.apply_discount"
    assert enclosing(src, "shop/pricing.py", 1) is None


EXPECTED = {   # scenario: {setup: (passed, label)}
    "callers_to_cents": {"files": (False, "WRONG"), "graph_no_hint": (False, "WRONG"),
                         "graph_hint_ignored": (False, "WRONG"), "graph_hint": (True, "CLEAN")},
    "impact_connect": {"files": (True, "CLEAN"), "graph_no_hint": (True, "CLEAN"),
                       "graph_hint_ignored": (True, "WASTEFUL"), "graph_hint": (True, "CLEAN")},
    "subclasses_order": {"files": (True, "CLEAN"), "graph_no_hint": (True, "CLEAN"),
                         "graph_hint_ignored": (True, "WASTEFUL"), "graph_hint": (True, "CLEAN")},
    "callers_subtotal": {"files": (True, "CLEAN"), "graph_no_hint": (True, "CLEAN"),
                         "graph_hint_ignored": (True, "CLEAN"), "graph_hint": (True, "CLEAN")},
}


def test_adoption_table():
    for name in ADOPTION_SCENARIOS:
        for setup in SETUPS:
            r, took = run_adoption(name, setup)
            assert (r.passed, r.rubric["label"]) == EXPECTED[name][setup], (name, setup)
            assert took == ("graph" if setup == "graph_hint" else "files")
            if setup != "graph_hint":
                assert r.graph_calls == 0      # graph tools offered and never called


def test_grep_first_misses_the_alias_and_the_hint_fixes_it():
    r, _ = run_adoption("callers_to_cents", "files")
    assert r.verdict["missing"] == ["shop.pricing.apply_discount"]
    # pricing.py was read, the call through cents was in context, and the answer did not use it
    assert [(u["call"], u["tool"]) for u in r.rubric["unused"]] == [(4, "read_file")]
    assert r.log[3]["args"] == {"path": "shop/pricing.py"}
    h, _ = run_adoption("callers_to_cents", "graph_hint")
    assert h.passed and [e["tool"] for e in h.log] == ["grep", "callers", "finish"]


def test_graph_tools_cost_schemas_when_unused_and_the_hint_costs_when_ignored():
    for name in ADOPTION_SCENARIOS:
        f, g, i = (run_adoption(name, s)[0].context_tokens for s in ("files", "graph_no_hint", "graph_hint_ignored"))
        assert f < g < i, name


def test_hint_is_cheaper_on_two_questions_and_dearer_on_two():
    cheaper = {name for name in ADOPTION_SCENARIOS
               if run_adoption(name, "graph_hint")[0].context_tokens < run_adoption(name, "files")[0].context_tokens}
    assert cheaper == {"callers_to_cents", "impact_connect"}


def test_rubric_labels_on_controls():
    assert LABELS == ("WRONG", "ERRORS", "WASTEFUL", "CLEAN")
    w = run_control("files_order_wander").rubric
    assert w["label"] == "WASTEFUL" and [u["tool"] for u in w["unused"]] == ["read_file", "read_file"]
    # list_files is used: the reads that follow name paths it listed
    assert run_control("graph_edit_refuse").rubric["label"] == "CLEAN"     # S1 is the host's refusal
    assert run_control("unknown_symbol").rubric["label"] == "ERRORS"
    assert run_control("no_answer").rubric["label"] == "WRONG"
    assert run_control("graph_to_cents").rubric == {"label": "CLEAN", "reason": "right with no error",
                                                    "unused": [], "unused_tokens": 0,
                                                    "unused_context_tokens": 0, "result_tokens": 107}


def test_ignored_hint_is_counted_as_unused():
    r, _ = run_adoption("subclasses_order", "graph_hint_ignored")
    assert [u["tool"] for u in r.rubric["unused"]][0] == "grep hint"
    assert any(line.startswith("  rubric WASTEFUL") and "hints 3" in line for line in report_lines(r))
