"""Quiz the agent through Ollama: answer questions about the fixture repository.

    python3 quiz/quiz_model.py --fake               # scripted runs, no Ollama
    python3 quiz/quiz_model.py [--model M] [--record PATH] [--hints]

--fake runs every scripted control (each must end exactly as it declares) and
then checks the graph against the hand written answers and, since day 6, runs
the eval over seeded repositories; since day 7 it rebuilds the results from the
recorded rows and reruns them. Live mode asks the model
every question with graph tools (graded) and with file tools only (reported).

Exit codes: 0 all pass, 1 some failed, 4 Ollama not ready.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from code_graph_agent.agent import report_json, report_lines, run_scenario  # noqa: E402
from code_graph_agent.index import build, dangling, load_repo, reindex, stale_files  # noqa: E402
from code_graph_agent.llm import DEFAULT_MODEL, OllamaClient, check_ollama  # noqa: E402
from code_graph_agent.scenario import PROBE_EDITS, SCENARIOS  # noqa: E402
from code_graph_agent.scripted import CONTROLS, check_control, run_control  # noqa: E402
from code_graph_agent.sim import ADOPTION_SCENARIOS, run_adoption  # noqa: E402
from code_graph_agent.tools import Workbench  # noqa: E402


def _say(ok: bool, text: str) -> bool:
    print(f"{'PASS' if ok else 'FAIL'} {text}")
    return bool(ok)


def fake_checks() -> list[bool]:
    out, runs = [], {}
    for name in CONTROLS:
        runs[name] = run_control(name)
        diffs = check_control(name, runs[name])
        out.append(_say(not diffs, f"control {name} ended as declared" + (f": {'; '.join(diffs)}" if diffs else "")))
    files = load_repo()
    g = build(files)
    bench = Workbench(g, files)
    found = {
        "callers_to_cents": {c["name"] for c in bench.call("callers", {"symbol": "shop.money.to_cents"})["callers"]},
        "impact_connect": {c["name"] for c in bench.call("callers", {"symbol": "shop.db.connect", "depth": 5})["callers"]},
        "subclasses_order": set(bench.call("subclasses", {"symbol": "shop.models.Order"})["subclasses"]),
    }
    sub = bench.call("callers", {"symbol": "shop.models.Order.subtotal"})
    found["callers_subtotal"] = {c["name"] for c in sub["callers"]} | {p["name"] for p in sub.get("possible", [])}
    for name, got in found.items():
        out.append(_say(got == SCENARIOS[name].expected, f"graph agrees with the hand written answer to {name}"
                        + (" (edges and possible callers)" if name == "callers_subtotal" else "")))
    out.append(_say(runs["files_grep_only"].verdict["missing"] == ["shop.pricing.apply_discount"],
                    "a grep for the name misses the call made through the `cents` alias"))
    for q in ("to_cents", "connect", "order", "subtotal"):
        gr, fi = runs[f"graph_{q}"], runs[f"files_{q}"]
        print(f"INFO {q}: graph {gr.calls} calls, {gr.context_tokens} context tokens; "
              f"files {fi.calls} calls, {fi.context_tokens} context tokens")
    out.append(_say(runs["graph_connect"].context_tokens * 3 < runs["files_connect"].context_tokens
                    and runs["files_order"].context_tokens < runs["graph_order"].context_tokens,
                    "graph is cheaper for three levels of callers, files are cheaper for one grep of class lines"))
    out.append(_say(runs["graph_subtotal_edges_only"].verdict["missing"] == ["shop.pricing.apply_discount"],
                    "trusting the edges alone misses the caller behind the untyped `order`"))
    put = bench.call("callers", {"symbol": "shop.db.Store.put"})
    out.append(_say([c["name"] for c in put["callers"]] == ["shop.orders.create_order"]
                    and [x["name"] for x in put.get("gaps", [])] == ["shop.db.Store.apply"],
                    "Store.put: create_order is an edge through `connect() -> Store`, Store.apply a getattr gap"))
    get = bench.call("callers", {"symbol": "shop.db.Store.get"})
    out.append(_say([x["name"] for x in get.get("possible", [])] == ["shop.api.handle_create"]
                    and "shop.api.handle_create" not in {c["name"] for c in get["callers"]},
                    "request.get is a possible caller of Store.get with a reason, never an edge"))
    st = g.stats()
    out.append(_say((st["untyped"], st["dynamic"], st["builtin_receiver_calls"]) == (2, 2, 3),
                    f"blind spots counted: {st['untyped']} untyped, {st['dynamic']} dynamic, "
                    f"{st['builtin_receiver_calls']} calls on built in values dropped"))
    out += stale_checks(runs)
    out += change_checks(runs)
    out += adoption_checks(runs)
    out += seeded_checks()
    out += report_checks()
    return out


def report_checks() -> list[bool]:
    """Day 7: the results rebuilt from recorded rows and rerun (D28 to D30)."""
    from code_graph_agent import report as rep
    from code_graph_agent.cli import ROWS
    loaded = rep.load([str(ROWS)])
    checked = rep.check(loaded)
    out = [_say(checked == (540, []), f"{checked[0]} recorded rows rerun from their seeds with {len(checked[1])} differences")]
    results = ROWS.parent / "RESULTS.md"
    out.append(_say(results.read_text(encoding="utf-8") == rep.report_markdown(loaded, checked),
                    "results/RESULTS.md is exactly the checked report"))
    d = rep.distinct(loaded.rows)
    h = rep.headline(d)
    out.append(_say(len(d) == 405 and (h["graph"]["passed"], h["files"]["passed"]) == (65, 52),
                    "counted once per repository: graph first 65 of 81, files 52 of 81"))
    p = rep.paired(d, "graph", "files")
    out.append(_say((p["questions"], p["cheaper"]) == (52, 49),
                    f"where both are right the graph is cheaper on 49 of 52 ({p['graph']} vs {p['files']} tokens)"))
    rows = [dict(r) for r in loaded.rows]
    rows[0]["context_tokens"] += 1
    t = rep.Loaded(rows=rows)
    out.append(_say(len(rep.check(t)[1]) == 1, "one changed token count in one row is found by the check"))
    return out


def seeded_checks() -> list[bool]:
    """Day 6: files, graph and both over 27 seeded repositories (D23 to D27)."""
    from code_graph_agent.seeded import run_grid, summary
    rows = run_grid()
    k, f = summary(rows, ("kind",)), summary(rows, ("factor", "value"))
    out = [_say(len(rows) == 540, "540 seeded runs: 4 factors, 3 values, 3 seeds, 3 questions, 5 setups")]
    out.append(_say(k["direct", "graph"]["passed"] == 36 and k["method", "graph"]["passed"] == 36,
                    "the graph-first agent is right on all 72 direct and method questions"))
    out.append(_say(all(r["passed"] == (r["aliased_direct"] == 0) for r in rows
                        if r["kind"] == "direct" and r["setup"] == "files"),
                    "files miss a direct question exactly when a direct caller imports the leaf under an alias"))
    bad = [r for r in rows if r["setup"] == "graph" and not r["passed"]]
    out.append(_say(bad and all(r["kind"] == "impact" and r["template"] != 0 and r["depth"] > 1 for r in bad),
                    f"all {len(bad)} graph failures are impact questions worded without 'through other functions'"))
    out.append(_say(all(c["passed"] == f[fa, v, "both"]["passed"] and c["mean_context"] > f[fa, v, "both"]["mean_context"]
                        for (fa, v, s), c in f.items() if s == "both_selective"),
                    "a selective hint is as right as an always on hint and dearer at every factor value"))
    for kind in ("direct", "impact", "method"):
        print(f"INFO seeded {kind}: " + ", ".join(f"{s} {k[kind, s]['passed']}/{k[kind, s]['runs']} "
                                                f"{k[kind, s]['mean_context']}" for s in
                                                ("files", "graph", "graph_unused", "both", "both_selective")))
    return out


def adoption_checks(runs) -> list[bool]:
    """Day 5: the grep-first agent, host hints and the rubric (D20, D21)."""
    out = []
    t = {(n, s): run_adoption(n, s)[0] for n in ADOPTION_SCENARIOS
         for s in ("files", "graph_no_hint", "graph_hint_ignored", "graph_hint")}
    out.append(_say(all(t[n, s].graph_calls == 0 for n in ADOPTION_SCENARIOS
                        for s in ("files", "graph_no_hint", "graph_hint_ignored")),
                    "the grep-first agent never calls a graph tool unless it follows a hint"))
    out.append(_say(not t["callers_to_cents", "graph_no_hint"].passed and t["callers_to_cents", "graph_hint"].passed
                    and t["callers_to_cents", "graph_hint"].rubric["label"] == "CLEAN",
                    "without the hint it misses the alias call (WRONG); with it, grep then callers is CLEAN"))
    out.append(_say(all(t[n, "graph_hint"].passed for n in ADOPTION_SCENARIOS),
                    "with hints followed, all four questions pass"))
    cheaper = {n for n in ADOPTION_SCENARIOS if t[n, "graph_hint"].context_tokens < t[n, "files"].context_tokens}
    out.append(_say(cheaper == {"callers_to_cents", "impact_connect"},
                    "the hint is cheaper than files on to_cents and connect, dearer on subclasses and subtotal"))
    out.append(_say([t["subclasses_order", "graph_hint_ignored"].rubric["label"],
                     t["impact_connect", "graph_hint_ignored"].rubric["label"]] == ["WASTEFUL", "WASTEFUL"],
                    "an ignored hint is counted as unused: two right runs become WASTEFUL"))
    labels = {r.rubric["label"] for r in runs.values()}
    out.append(_say(labels == {"WRONG", "ERRORS", "WASTEFUL", "CLEAN"}
                    and runs["graph_edit_refuse"].rubric["label"] == "CLEAN",
                    "the controls cover every label, and S1 is the host's refusal, not an agent error"))
    for n in ADOPTION_SCENARIOS:
        print(f"INFO adoption {n}: " + ", ".join(f"{s} {t[n, s].rubric['label']} {t[n, s].context_tokens}"
                                              for s in ("files", "graph_no_hint", "graph_hint_ignored", "graph_hint")))
    return out


def change_checks(runs) -> list[bool]:
    """Day 4: a rename passes only if the repository does (D17, D18)."""
    out = []
    g = runs["graph_rename"].verdict["change"]
    out.append(_say(runs["graph_rename"].passed and runs["files_rename"].passed and g["leftover_text"] == [],
                    "the full rename passes in both modes: tests pass, to_cents gone, no lost caller, no new site"))
    t = runs["files_rename_tests_pass"].verdict["change"]
    out.append(_say(t["tests_pass"] and not runs["files_rename_tests_pass"].passed
                    and t["lost_callers"] == ["shop.models.Order.total"],
                    "missing the call in Order.total passes the fixture tests and fails on the fresh index"))
    c = runs["graph_rename_callers_only"].verdict["change"]
    out.append(_say(not c["tests_pass"] and len(c["new_sites"]) == 2,
                    "renaming only what callers lists leaves both imports: ImportError and 2 missing sites"))
    files = load_repo()
    ref = Workbench(build(files), files, "graph", "reindex", change=True).call("references", {"symbol": "to_cents"})
    out.append(_say([i.get("alias") for i in ref["imports"]] == [None, "cents"] and len(ref["calls"]) == 3
                    and sum("through_alias" in x for x in ref["calls"]) == 1,
                    "references gives 2 imports (one aliased as cents) and 3 calls, one written through the alias"))
    out.append(_say(runs["rename_ambiguous_edit"].passed and runs["rename_ambiguous_edit"].rules == ["E2"],
                    "an edit of the bare name in models.py is E2, the agent edits each line instead"))
    print(f"INFO rename: graph {runs['graph_rename'].calls} calls, {runs['graph_rename'].context_tokens} context "
          f"tokens; files {runs['files_rename'].calls} calls, {runs['files_rename'].context_tokens}")
    return out


def stale_checks(runs) -> list[bool]:
    """Day 3: a graph older than the files is never trusted silently (D13, D14)."""
    out = []
    files = load_repo()
    r = runs["graph_edit_reindex"]
    out.append(_say(r.passed and r.reindexed == [["shop/orders.py", "shop/pricing.py"]],
                    "after the edit, reindex rebuilds pricing.py and its importer orders.py and answers right"))
    s = runs["graph_edit_stale"]
    out.append(_say(not s.passed and s.verdict["extra"] == ["shop.pricing.apply_discount"] and s.stale_answers == 1,
                    "the stale policy answers from the old graph and keeps apply_discount"))
    out.append(_say(runs["graph_edit_refuse"].passed and runs["graph_edit_refuse"].rules == ["S1"],
                    "refuse returns S1 and the agent answers from the edited files"))
    out.append(_say(not runs["edit_skipped"].passed and runs["edit_skipped"].verdict["edited"] is False,
                    "the right names without making the edit fail the verdict"))
    g = build(files)
    for name, (p, o, n) in PROBE_EDITS.items():
        new = dict(files, **{p: files[p].replace(o, n, 1)})
        full = build(new)
        part, done = reindex(g, new, stale_files(g, new))
        only, _ = reindex(g, new, stale_files(g, new), follow_importers=False)
        same = lambda x: set(x.edges) == set(full.edges) and set(x.unresolved) == set(full.unresolved)  # noqa: E731
        out.append(_say(same(part) and (same(only) == (name == "drop_cents")),
                        f"{name}: reindex with importers ({len(done)} files) equals a full rebuild; that file only "
                        f"{'also does' if same(only) else 'does not'}"
                        + (f" ({len(dangling(only))} dangling edges)" if dangling(only) else "")))
    print(f"INFO after edit: graph reindex {r.calls} calls, {r.context_tokens} context tokens; "
          f"refuse {runs['graph_edit_refuse'].calls} calls, {runs['graph_edit_refuse'].context_tokens}; "
          f"files {runs['files_edit'].calls} calls, {runs['files_edit'].context_tokens}")
    return out


def live(model: str, record: str | None, hints: bool = False) -> list[bool]:
    out = []
    for sc in SCENARIOS.values():
        for mode in ("graph", "files"):
            r = run_scenario(OllamaClient(model=model), sc, mode=mode, hints=hints)    # an edit question uses reindex
            print("\n".join(report_lines(r)))
            if record:
                with open(record, "a", encoding="utf-8") as fh:
                    fh.write(json.dumps({"model": model, **report_json(r)}, sort_keys=True) + "\n")
            print(f"INFO {sc.name} {mode}: rubric {r.rubric['label']}, {r.graph_calls} graph calls")
            if mode == "graph":
                out.append(_say(r.passed, f"{sc.name} with graph tools"))
            else:
                print(f"INFO {sc.name} files: {'passed' if r.passed else 'failed'}")
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--fake", action="store_true")
    ap.add_argument("--model", default=DEFAULT_MODEL)
    ap.add_argument("--record")
    ap.add_argument("--hints", action="store_true", help="add graph hints to grep results (day 5)")
    a = ap.parse_args(argv)
    if a.fake:
        res = fake_checks()
    else:
        ok, msg = check_ollama(a.model)
        if not ok:
            print(msg)
            return 4
        res = live(a.model, a.record, a.hints)
    print(f"{sum(res)}/{len(res)} passed")
    return 0 if all(res) else 1


if __name__ == "__main__":
    sys.exit(main())
