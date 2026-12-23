"""Quiz the agent through Ollama: answer questions about the fixture repository.

    python3 quiz/quiz_model.py --fake               # scripted runs, no Ollama
    python3 quiz/quiz_model.py [--model M] [--record PATH]

--fake runs every scripted control (each must end exactly as it declares) and
then checks the graph against the hand written answers. Live mode asks the model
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
from code_graph_agent.index import build, load_repo  # noqa: E402
from code_graph_agent.llm import DEFAULT_MODEL, OllamaClient, check_ollama  # noqa: E402
from code_graph_agent.scenario import SCENARIOS  # noqa: E402
from code_graph_agent.scripted import CONTROLS, check_control, run_control  # noqa: E402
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
    return out


def live(model: str, record: str | None) -> list[bool]:
    out = []
    for sc in SCENARIOS.values():
        for mode in ("graph", "files"):
            r = run_scenario(OllamaClient(model=model), sc, mode=mode)
            print("\n".join(report_lines(r)))
            if record:
                with open(record, "a", encoding="utf-8") as fh:
                    fh.write(json.dumps({"model": model, **report_json(r)}, sort_keys=True) + "\n")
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
    a = ap.parse_args(argv)
    if a.fake:
        res = fake_checks()
    else:
        ok, msg = check_ollama(a.model)
        if not ok:
            print(msg)
            return 4
        res = live(a.model, a.record)
    print(f"{sum(res)}/{len(res)} passed")
    return 0 if all(res) else 1


if __name__ == "__main__":
    sys.exit(main())
