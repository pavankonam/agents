"""Day 6: seeded repositories and the eval over them (D23 to D27)."""

import importlib
import sys
from dataclasses import replace

import pytest

from code_graph_agent import sim
from code_graph_agent.gen import KINDS, METHOD_CALLERS, Shape, generate
from code_graph_agent.index import build, load_repo
from code_graph_agent.seeded import BASE, SEEDS, grid, run_grid, run_one, summary, table_lines
from code_graph_agent.tools import MAX_DEPTH, Workbench, _walk, blind_spots


def _repos():
    seen = set()
    for _, _, shape in grid():
        for seed in SEEDS:
            if (seed, shape) not in seen:
                seen.add((seed, shape))
                yield generate(seed, shape)


def test_same_seed_same_repository_and_the_seed_matters():
    assert generate(1).files == generate(1).files
    assert generate(1).files != generate(2).files
    with pytest.raises(ValueError):
        Shape(modules=1)


def test_every_generated_repository_runs(tmp_path, monkeypatch):
    for i, repo in enumerate(_repos()):
        root = tmp_path / f"r{i}"
        for path, text in repo.files.items():
            (root / path).parent.mkdir(parents=True, exist_ok=True)
            (root / path).write_text(text)
        monkeypatch.syspath_prepend(str(root))
        for m in [m for m in sys.modules if m == "app" or m.startswith("app.")]:
            del sys.modules[m]
        mods = {p[:-3].replace("/", "."): importlib.import_module(p[:-3].replace("/", "."))
                for p in repo.files if not p.endswith("__init__.py")}
        get = lambda q: getattr(mods[q.rsplit(".", 1)[0]], q.rsplit(".", 1)[1])   # noqa: E731
        for k, level in enumerate(repo.levels):
            for q in level:
                assert get(q)(1) == 1 + 1 + k + 1          # the leaf adds 1, each level adds 1
        cls_name, meth = repo.method.split(".")[-2:]
        obj = getattr(mods["app.m0"], cls_name)()
        for q in repo.method_callers:
            assert get(q)(obj, 3) == 6
    for m in [m for m in sys.modules if m == "app" or m.startswith("app.")]:
        del sys.modules[m]


def test_graph_agrees_with_the_plan_on_every_repository():
    for repo in _repos():
        g = build(repo.files)
        direct = {c["name"] for c in _walk(g, repo.leaf, 1, forward=False)}
        assert direct == set(repo.levels[0]), repo.facts()
        deep = {c["name"] for c in _walk(g, repo.leaf, MAX_DEPTH, forward=False)}
        assert deep == {q for lv in repo.levels for q in lv}
        typed = {c["name"] for c in _walk(g, repo.method, 1, forward=False)}
        assert typed == {q for q, t in repo.method_callers.items() if t}
        possible, gaps = blind_spots(g, [repo.method])
        assert {p["name"] for p in possible} == {q for q, t in repo.method_callers.items() if not t}
        assert gaps == []


def test_each_factor_changes_only_what_it_names():
    lo, hi = generate(1, replace(BASE, alias_rate=0.0)), generate(1, replace(BASE, alias_rate=0.7))
    assert lo.levels == hi.levels and lo.method_callers == hi.method_callers and lo.templates == hi.templates
    assert lo.aliased == set() and hi.aliased
    assert generate(1, replace(BASE, alias_rate=0.3)).aliased <= hi.aliased     # a higher rate keeps lower ones
    u0, u7 = generate(1, replace(BASE, untyped_share=0.0)), generate(1, replace(BASE, untyped_share=0.7))
    assert u0.levels == u7.levels and u0.aliased == u7.aliased
    assert sum(not t for t in u0.method_callers.values()) == 0
    assert sum(not t for t in u7.method_callers.values()) == round(0.7 * METHOD_CALLERS)
    assert [len(lv) for lv in generate(1, replace(BASE, depth=3)).levels] == [3, 2, 2]
    assert len(generate(1, replace(BASE, modules=16)).files) == 17


def test_selective_hint_fires_only_where_text_search_misses():
    files = load_repo()
    b = Workbench(build(files), files, "graph", hints="selective")
    assert b.call("grep", {"pattern": r"\bto_cents\b"})["hint"]["symbols"][0]["text_search_misses"]
    assert "hint" in b.call("grep", {"pattern": r"^class \w+\(.*\bOrder\b"})
    assert "hint" not in b.call("grep", {"pattern": r"\bsubtotal\b"})      # grep sees the untyped call line
    assert "hint" not in b.call("grep", {"pattern": r"\bconnect\b"})       # imported by name everywhere
    with pytest.raises(ValueError):
        Workbench(build(files), files, "graph", hints="sometimes")


@pytest.fixture(scope="module")
def rows():
    return run_grid()


def test_grid_size_and_shape(rows):
    assert len(rows) == 4 * 3 * len(SEEDS) * len(KINDS) * 5
    assert len(table_lines(rows)) == 1 + 12 + 3 + 3


def test_graph_first_is_right_on_every_direct_and_method_question(rows):
    s = summary(rows, ("kind",))
    assert (s["direct", "graph"]["passed"], s["method", "graph"]["passed"]) == (36, 36)
    assert s["method", "files"]["passed"] == 36               # grep sees an untyped call line too
    # files miss exactly the direct callers that import the leaf under another name
    for r in rows:
        if r["kind"] == "direct" and r["setup"] == "files":
            assert r["passed"] == (r["aliased_direct"] == 0)


def test_every_graph_failure_is_wording_and_widening_the_cue_fixes_it(rows, monkeypatch):
    bad = [r for r in rows if r["setup"] == "graph" and not r["passed"]]
    assert len(bad) == 22 and all(r["kind"] == "impact" and r["template"] != 0 and r["depth"] > 1 for r in bad)
    monkeypatch.setattr(sim, "DEEP_CUES", sim.DEEP_CUES + ("indirectly", "callers of its callers"))
    for r in bad[:4]:
        repo = generate(r["seed"], replace(BASE, **{r["factor"]: r["value"]}))
        assert run_one(repo, "impact", "graph")["passed"]


def test_hints_followed_match_the_graph_and_cost_less_than_files(rows):
    s = summary(rows, ("kind",))
    for kind in KINDS:
        assert s[kind, "both"]["passed"] == s[kind, "graph"]["passed"]
        assert s[kind, "graph"]["mean_context"] < s[kind, "both"]["mean_context"]
    assert s["direct", "both"]["mean_context"] < s["direct", "files"]["mean_context"]
    assert s["impact", "both"]["mean_context"] < s["impact", "files"]["mean_context"]
    assert s["method", "both"]["mean_context"] > s["method", "files"]["mean_context"]


def test_selective_hint_is_as_right_and_dearer_than_always(rows):
    s = summary(rows, ("factor", "value"))
    for (factor, value, setup), cell in s.items():
        if setup == "both_selective":
            assert cell["passed"] == s[factor, value, "both"]["passed"]
            assert cell["mean_context"] > s[factor, value, "both"]["mean_context"]
    assert s["alias_rate", 0.0, "both_selective"]["mean_context"] == s["alias_rate", 0.0, "graph_unused"]["mean_context"]


def test_size_costs_files_and_untyped_receivers_cost_the_graph(rows):
    s = summary(rows, ("factor", "value"))
    files = [s["modules", v, "files"]["mean_context"] for v in (4, 8, 16)]
    graph = [s["modules", v, "graph"]["mean_context"] for v in (4, 8, 16)]
    assert files[0] < files[1] < files[2] and max(graph) - min(graph) < 30
    g = [s["untyped_share", v, "graph"]["mean_context"] for v in (0.0, 0.3, 0.7)]
    assert g[0] < g[1] < g[2]
    a = [s["alias_rate", v, "files"]["passed"] for v in (0.0, 0.3, 0.7)]
    assert a[0] > a[2] and all(s["alias_rate", v, "graph"]["passed"] == 7 for v in (0.0, 0.3, 0.7))
