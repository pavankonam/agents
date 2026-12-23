"""Command line. Exit codes: 0 pass, 1 fail, 2 usage error, 4 Ollama not ready."""

from __future__ import annotations

import argparse
import json

from .agent import report_json, report_lines, run_scenario
from .index import build, load_repo
from .llm import DEFAULT_MODEL, OllamaClient, check_ollama
from .scenario import SCENARIOS
from .scripted import CONTROLS, check_control, run_control
from .tools import GRAPH_TOOLS, FILE_TOOLS, MODES, Workbench


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="code_graph_agent")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("index", help="build the graph of the fixture repository and print what it holds")
    q = sub.add_parser("query", help="call one graph or file tool by hand")
    q.add_argument("tool", choices=sorted({**GRAPH_TOOLS, **FILE_TOOLS}))
    q.add_argument("arg", nargs="?", default="")
    q.add_argument("--depth", type=int, default=1)
    sub.add_parser("controls", help="run every scripted control, no Ollama")
    r = sub.add_parser("run", help="ask a local model one question, or run one control")
    r.add_argument("--scenario", choices=sorted(SCENARIOS), default="callers_to_cents")
    r.add_argument("--mode", choices=sorted(MODES), default="graph")
    r.add_argument("--model", default=DEFAULT_MODEL)
    r.add_argument("--control", choices=sorted(CONTROLS), help="replay a scripted control instead")
    r.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)

    if a.cmd == "index":
        files = load_repo()
        g = build(files)
        print(f"{len(files)} files, {json.dumps(g.stats())}")
        for u in g.unresolved:
            reach = f" may reach {', '.join(u.targets)}" if u.targets else ""
            print(f"  {u.kind} {u.text} in {u.src} at {u.path}:{u.line}: {u.reason}{reach}")
        return 0
    if a.cmd == "query":
        files = load_repo()
        bench = Workbench(build(files), files, "graph")
        key = {"find_symbol": "name", "grep": "pattern", "read_file": "path"}.get(a.tool, "symbol")
        args = {} if a.tool == "list_files" else {key: a.arg}
        if a.tool in ("callers", "callees"):
            args["depth"] = a.depth
        print(json.dumps(bench.call(a.tool, args), indent=2))
        return 0
    if a.cmd == "controls":
        bad = 0
        for name, c in CONTROLS.items():
            res = run_control(name)
            diffs = check_control(name, res)
            bad += bool(diffs)
            print(f"{'ok ' if not diffs else 'BAD'} {name:<26} {c.mode:<5} {'PASS' if res.passed else 'FAIL'} "
                  f"calls {res.calls:>2} context {res.context_tokens:>5}  {'; '.join(diffs) or c.note}")
        return 1 if bad else 0
    if a.control:
        res = run_control(a.control)
    else:
        ok, msg = check_ollama(a.model)
        if not ok:
            print(msg)
            return 4
        res = run_scenario(OllamaClient(a.model), SCENARIOS[a.scenario], mode=a.mode)
    print(json.dumps(report_json(res), indent=2) if a.json else "\n".join(report_lines(res)))
    return 0 if res.passed else 1
