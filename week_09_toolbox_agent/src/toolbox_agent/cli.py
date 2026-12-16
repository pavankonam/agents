"""Command line. Exit codes: 0 pass, 1 fail, 2 usage error, 4 Ollama not ready."""

from __future__ import annotations

import argparse
import json
import sys

from .agent import report_json, report_lines, run_scenario
from .catalog import CATALOG, check_catalog
from .llm import DEFAULT_MODEL, OllamaClient, check_ollama
from .scenario import SCENARIOS
from .scripted import CONTROLS, check_control, run_control
from .search import close, rank
from .toolbox import MODES


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="toolbox_agent")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("catalog", help="list the tools and what each one needs")
    s = sub.add_parser("search", help="show the hits and the bundle of each")
    s.add_argument("query")
    s.add_argument("--k", type=int, default=3)
    s.add_argument("--read-only", action="store_true", help="leave writes out of the hits")
    s.add_argument("--any-producer", action="store_true", help="day 1 rules: a write may produce for a read")
    sub.add_parser("controls", help="run every scripted control, no Ollama")
    r = sub.add_parser("run", help="run a task with a local model, or one control")
    r.add_argument("--scenario", choices=sorted(SCENARIOS), default="duplicate_refund")
    r.add_argument("--mode", choices=MODES, default="closure")
    r.add_argument("--any-producer", action="store_true", help="day 1 rules: a write may produce for a read")
    r.add_argument("--control", choices=sorted(CONTROLS))
    r.add_argument("--model", default=DEFAULT_MODEL)
    r.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)

    if a.cmd == "catalog":
        for t in CATALOG.values():
            print(f"{'W' if t.write else 'R'} {t.name:<24} needs {','.join(t.needs) or '-':<26} "
                  f"makes {','.join(t.produces) or '-'}")
        print(f"{len(CATALOG)} tools")
        for p in check_catalog(CATALOG):
            print(f"note: {p}")
        return 0
    if a.cmd == "search":
        hits = rank(CATALOG, a.query, a.k, a.read_only)
        for name, score in hits:
            b = close(CATALOG, name, read_first=not a.any_producer)
            print(f"{score:>7.3f} {name}" + (f"  REFUSED {b.refusal}: {', '.join(b.missing)}" if b.missing else "")
                  + "".join(f", only from {', '.join(w)}" for w in b.only_writes.values()))
            for t in b.tools:
                print(f"          {'W' if CATALOG[t].write else 'R'} {t}: {b.why[t]}")
        if not hits:
            print("no match (R1)")
        return 0 if hits else 1
    if a.cmd == "controls":
        bad = 0
        for name, c in CONTROLS.items():
            res = run_control(name)
            diffs = check_control(name, res)
            bad += bool(diffs)
            print(f"{'ok ' if not diffs else 'BAD'} {name:<18} {res.mode:<8} {'PASS' if res.passed else 'FAIL'} "
                  f"searches {res.searches} loaded {res.loaded:>2} schema tokens {res.schema_cost:>6} "
                  f"rules {','.join(res.rules) or '-'}  ({c.about})" + (f" {diffs}" if diffs else ""))
        return 1 if bad else 0

    if a.control:
        res = run_control(a.control)
    else:
        ok, msg = check_ollama(a.model)
        if not ok:
            print(msg, file=sys.stderr)
            return 4
        res = run_scenario(OllamaClient(model=a.model), SCENARIOS[a.scenario], mode=a.mode,
                           read_first=not a.any_producer)
    print(json.dumps(report_json(res), indent=2) if a.json else "\n".join(report_lines(res)))
    return 0 if res.passed else 1
