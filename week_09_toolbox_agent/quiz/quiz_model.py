"""Quiz the agent through Ollama: find the tools a task needs, run them, prove it landed.

    python3 quiz/quiz_model.py --fake               # scripted runs, no Ollama
    python3 quiz/quiz_model.py [--model M] [--record PATH]

--fake runs every scripted control (each must end exactly as it declares) and
then checks the search itself. Live mode runs the model with closure search
(graded) and with top hits only and all tools loaded (reported, for comparison).

Exit codes: 0 all pass, 1 some failed, 4 Ollama not ready.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from toolbox_agent.agent import report_json, report_lines, run_scenario  # noqa: E402
from toolbox_agent.catalog import CATALOG  # noqa: E402
from toolbox_agent import report as rep  # noqa: E402
from toolbox_agent.evals import evaluate, summary  # noqa: E402
from toolbox_agent.llm import DEFAULT_MODEL, OllamaClient, check_ollama  # noqa: E402
from toolbox_agent.rubric import grade  # noqa: E402
from toolbox_agent.scenario import SCENARIOS  # noqa: E402
from toolbox_agent.scripted import CONTROLS, PLAYS, check_control, play, run_control  # noqa: E402
from toolbox_agent.search import close  # noqa: E402
from toolbox_agent.simulated import drift, sweep  # noqa: E402


def _say(ok: bool, text: str) -> bool:
    print(f"{'PASS' if ok else 'FAIL'} {text}")
    return bool(ok)


def fake_checks() -> list[bool]:
    out, runs = [], {}
    for name in CONTROLS:
        runs[name] = run_control(name)
        diffs = check_control(name, runs[name])
        out.append(_say(not diffs, f"control {name} ended as declared" + (f": {'; '.join(diffs)}" if diffs else "")))
    ref, top, every = runs["reference"], runs["topk_same_calls"], runs["all_tools"]
    out.append(_say(ref.passed and not top.passed, "same calls: closure search finishes, top hits only does not"))
    out.append(_say(ref.schema_cost < runs["topk_searcher"].schema_cost < every.schema_cost,
                    f"schema tokens: closure {ref.schema_cost}, top hits with more searches "
                    f"{runs['topk_searcher'].schema_cost}, all tools {every.schema_cost}"))
    bundles = {n: close(CATALOG, n) for n in CATALOG}
    refused = {n: b.refusal for n, b in bundles.items() if not b.complete}
    out.append(_say(refused == {"docs_archive": "C4", "approvals_get": "C7", "shipping_get_label": "C7",
                                "shipping_get_claim": "C7", "stock_get_reservation": "C7"},
                    "five tools are refused: one id nobody issues (C4), four that only a write issues (C7)"))
    reads = [n for n, t in CATALOG.items() if not t.write]
    old, new = (sum(any(CATALOG[t].write for t in close(CATALOG, n, read_first=rf).tools) for n in reads)
                for rf in (False, True))
    out.append(_say((old, new) == (5, 0), f"reads whose bundle holds a write: {old} under day 1 rules, {new} now"))
    out.append(_say(runs["invoice_lookup"].passed and not runs["invoice_day1_rules"].passed,
                    "same search on a question: lookup with C7, an invoice nobody asked for without it"))
    out.append(_say(all(t.confirm in bundles[n].tools for n, t in CATALOG.items() if t.write),
                    "every write comes with the read that confirms it"))
    out.append(_say(runs["charges_down"].passed and not runs["charges_down_no_health"].passed,
                    "charge list down, same calls: the search finds the detour only when it looks at health"))
    void = close(CATALOG, "billing_void_invoice", down=frozenset({"billing_list_invoices"}))
    out.append(_say(void.refusal == "H2" and "billing_create_invoice" not in void.tools,
                    "a lookup that is down is never replaced by a write that issues the same id"))
    one, more = sweep(100), sweep(100, last_tries=4)
    out.append(_say(one["health"]["failed_calls"] < one["plain"]["failed_calls"] and one["health"]["failed_calls"] < more["health"]["failed_calls"]
                    and more["only_health"] > more["only_plain"],
                    f"100 outage seeds: {one['health']['failed_calls']} failed calls with health, "
                    f"{one['plain']['failed_calls']} without; at equal patience health passes "
                    f"{more['only_health']} more and loses {more['only_plain']}"))
    out.append(_say(runs["renamed"].passed and not runs["renamed_stale"].passed
                    and runs["new_required_id"].passed and not runs["new_id_refresh_only"].passed,
                    "catalog changes, same calls: finished only when the host rebuilds the touched bundle"))
    out.append(_say(runs["unrelated_change"].rules == [], "a change outside the bundle is not mentioned to the model"))
    d = {s: {k: sum(x[k] for x in kinds.values()) for k in ("runs", "passed", "refused_calls", "unconfirmed")}
         for s, kinds in drift().items()}
    out.append(_say(d["rebuild"]["passed"] == d["refresh"]["passed"] > d["stale"]["passed"]
                    and d["rebuild"]["refused_calls"] < d["refresh"]["refused_calls"]
                    and d["rebuild"]["unconfirmed"] < d["refresh"]["unconfirmed"],
                    f"{d['rebuild']['runs']} changes, rebuild / refresh / stale: passed "
                    + " / ".join(str(x["passed"]) for x in d.values()) + ", refunds never confirmed "
                    + " / ".join(str(x["unconfirmed"]) for x in d.values())))
    plays = {(n, m): grade(play(n, m)) for n in PLAYS for m in ("closure", "topk", "all")}
    out.append(_say(all(g["label"] == ("CLEAN" if m == "closure" else "EXTRA") for (_, m), g in plays.items()),
                    "four scenarios: the bundle ends CLEAN, top hits and all tools pass with EXTRA"))
    out.append(_say(all(min(plays[n, "all"]["unused_share"] for n in PLAYS) > g["unused_share"]
                        for (_, m), g in plays.items() if m != "all"),
                    "schema tokens on tools never called, top hits: "
                    + ", ".join(f"{plays[n, 'topk']['unused_share']:.0%}" for n in PLAYS) + "; all tools: "
                    + ", ".join(f"{plays[n, 'all']['unused_share']:.0%}" for n in PLAYS)))
    mail, spare = runs["parcel_and_mail"].verdict, runs["spare_approval"].verdict
    out.append(_say(all(v["goal_done"] and v["confirmed"] and not v["passed"] for v in (mail, spare)),
                    "a finished goal does not excuse a mail or an approval nobody asked for"))
    e = summary(evaluate(200))
    out.append(_say(all(x["other"] == 0 for x in e.values()) and e["closure"]["passed"] > e["top 3"]["passed"],
                    "200 seeded variants, passed: " + ", ".join(f"{s} {x['passed']}" for s, x in e.items())
                    + "; every loss is the cap on loaded tools"))
    one = e["top 1"]
    out.append(_say(one["closure_cost"]["searches"] < one["cost"]["searches"] and e["closure"]["unconfirmed"] == 0 < one["unconfirmed"],
                    f"against one hit per search, closure takes {one['closure_cost']['searches']} searches instead of "
                    f"{one['cost']['searches']} and leaves {e['closure']['unconfirmed']} writes unconfirmed instead of {one['unconfirmed']}"))
    results = Path(__file__).resolve().parents[1] / "results"
    loaded = rep.load([str(results / "sim_eval.jsonl")])
    checked = rep.check(loaded)
    out.append(_say(checked == (800, []) and rep.report_json(loaded)["agents"]["simulated"] == e,
                    f"report: {checked[0]} recorded simulated rows rerun, {len(checked[1])} differ, "
                    "and the rebuilt summary is the one eval gives"))
    out.append(_say((results / "RESULTS.md").read_text() == rep.report_markdown(loaded, checked),
                    "results/RESULTS.md is exactly what report rebuilds from the record"))
    return out


def live(model: str, record: str | None) -> list[bool]:
    out = []
    for sc in SCENARIOS.values():
        for mode in ("closure", "topk", "all"):
            r = run_scenario(OllamaClient(model=model), sc, mode=mode)
            print("\n".join(report_lines(r)))
            if record:
                with open(record, "a", encoding="utf-8") as fh:
                    fh.write(json.dumps({"model": model, **report_json(r)}, sort_keys=True) + "\n")
            if mode == "closure":
                out.append(_say(r.passed, f"{sc.name} with closure search"))
            else:
                print(f"INFO {sc.name} {mode}: {'passed' if r.passed else 'failed'}")
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--fake", action="store_true")
    ap.add_argument("--model", default=DEFAULT_MODEL)
    ap.add_argument("--record")
    a = ap.parse_args(argv)
    if a.fake:
        res = fake_checks()
    else:
        ok, msg = check_ollama(a.model)
        if not ok:
            print(msg, file=sys.stderr)
            return 4
        res = live(a.model, a.record)
    print(f"{sum(res)}/{len(res)} checks passed")
    return 0 if all(res) else 1


if __name__ == "__main__":
    sys.exit(main())
