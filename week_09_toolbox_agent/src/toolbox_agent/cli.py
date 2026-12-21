"""Command line. Exit codes: 0 pass, 1 fail (for report: the check found a difference), 2 usage error, 4 Ollama not ready."""

from __future__ import annotations

import argparse
import json
import sys

from .agent import report_json, report_lines, run_scenario
from .catalog import CATALOG, check_catalog
from .changes import apply_change, parse_change
from .evals import evaluate, summary_lines
from .health import seeded_outages
from .llm import DEFAULT_MODEL, OllamaClient, check_ollama
from . import report as rep
from .rubric import grade
from .scenario import SCENARIOS
from .scripted import CONTROLS, PLAYS, check_control, play, run_control
from .search import close, rank
from .simulated import drift, sweep
from .toolbox import MODES, SYNCS


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="toolbox_agent")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("catalog", help="list the tools and what each one needs")
    s = sub.add_parser("search", help="show the hits and the bundle of each")
    s.add_argument("query")
    s.add_argument("--k", type=int, default=3)
    s.add_argument("--read-only", action="store_true", help="leave writes out of the hits")
    s.add_argument("--any-producer", action="store_true", help="day 1 rules: a write may produce for a read")
    s.add_argument("--down", action="append", default=[], metavar="TOOL", help="treat this tool as down")
    o = sub.add_parser("outages", help="seeded outages, the same simulated agent with and without health, no Ollama")
    o.add_argument("--seeds", type=int, default=200)
    o.add_argument("--rate", type=float, default=0.15)
    o.add_argument("--last-tries", type=int, default=1, help="calls the agent still makes after an H2 refusal")
    sub.add_parser("drift", help="every catalog change to the refund chain, the same simulated agent, no Ollama")
    sub.add_parser("rubric", help="grade the calls of every scenario in every mode, no Ollama")
    e = sub.add_parser("eval", help="seeded variants of wording, catalog size and cap on every stack")
    e.add_argument("--seeds", type=int, default=200)
    e.add_argument("--live", action="store_true", help="a local model instead of the simulated agent")
    e.add_argument("--model", default=DEFAULT_MODEL)
    e.add_argument("--record", metavar="PATH", help="append one JSON line per run")
    p = sub.add_parser("report", help="rebuild the results from rows recorded by eval --record, no Ollama")
    p.add_argument("paths", nargs="+", metavar="PATH")
    p.add_argument("--format", choices=("text", "markdown", "json"), default="text")
    p.add_argument("--check", action="store_true",
                   help="compare every row's variant with its seed and rerun the rows of the simulated agent")
    p.add_argument("--out", metavar="PATH", help="write the report here instead of printing it")
    sub.add_parser("controls", help="run every scripted control, no Ollama")
    r = sub.add_parser("run", help="run a task with a local model, or one control")
    r.add_argument("--scenario", choices=sorted(SCENARIOS), default="duplicate_refund")
    r.add_argument("--mode", choices=MODES, default="closure")
    r.add_argument("--any-producer", action="store_true", help="day 1 rules: a write may produce for a read")
    r.add_argument("--outage-seed", type=int, help="seeded outages for this run")
    r.add_argument("--no-health", action="store_true", help="the search ignores which tools failed")
    r.add_argument("--change", action="append", default=[], metavar="KIND:TOOL[:VALUE]@STEP",
                   help="change the catalog during the run, for example param:billing_create_refund:ticket_id:ticket_id@4")
    r.add_argument("--sync", choices=SYNCS, help="what the host does about a change (default: rebuild with closure)")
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
        unknown = sorted(set(a.down) - set(CATALOG))
        if unknown:
            print(f"no such tool: {', '.join(unknown)}", file=sys.stderr)
            return 2
        hits = rank(CATALOG, a.query, a.k, a.read_only)
        for name, score in hits:
            b = close(CATALOG, name, read_first=not a.any_producer, down=frozenset(a.down))
            print(f"{score:>7.3f} {name}" + (f"  REFUSED {b.refusal}: {', '.join(b.missing)}" if b.missing else "")
                  + "".join(f", only from {', '.join(w)}" for w in b.only_writes.values())
                  + (f"  REFUSED H2: {', '.join(b.down)} down" if b.refusal == "H2" else ""))
            for t in b.tools:
                print(f"          {'W' if CATALOG[t].write else 'R'} {t}: {b.why[t]}")
        if not hits:
            print("no match (R1)")
        return 0 if hits else 1
    if a.cmd == "outages":
        if min(a.seeds, a.last_tries) < 1 or not 0 < a.rate <= 1:
            print("--seeds and --last-tries must be at least 1 and --rate above 0, at most 1", file=sys.stderr)
            return 2
        res = sweep(a.seeds, a.rate, a.last_tries)
        print(f"{res['hit']} of {res['seeds']} seeds hit a tool the refund can use")
        for key in ("health", "plain"):
            x = res[key]
            print(f"{key:<7} passed {x['passed']:>3}  failed calls {x['failed_calls']:>4}  steps {x['steps']:>5}")
        print(f"only health passed {res['only_health']}, only plain passed {res['only_plain']}")
        return 0
    if a.cmd == "drift":
        for sync, kinds in drift().items():
            for kind, x in kinds.items():
                print(f"{sync:<8} {kind:<9} passed {x['passed']:>2} of {x['runs']}  searches {x['searches']:>3}  "
                      f"refused calls {x['refused_calls']:>3}  steps {x['steps']:>3}  "
                      f"refunds never confirmed {x['unconfirmed']}  schema tokens {x['schema_tokens']}")
        return 0
    if a.cmd == "rubric":
        for name in PLAYS:
            for mode in MODES:
                res = play(name, mode)
                g = grade(res)
                print(f"{name:<17} {mode:<8} {g['label']:<11} goal {g['goal']}  confirmed {g['confirmed']}  "
                      f"stray {g['stray']}  extra searches {g['extra_searches']}  never called {g['unused']:>2} of "
                      f"{res.loaded:>2}  schema tokens {res.schema_cost:>5}, {g['unused_share']:.0%} on those")
        return 0
    if a.cmd == "eval":
        if a.seeds < 1:
            print("--seeds must be at least 1", file=sys.stderr)
            return 2
        if a.live:
            ok, msg = check_ollama(a.model)
            if not ok:
                print(msg, file=sys.stderr)
                return 4
        rows = evaluate(a.seeds, (lambda: OllamaClient(model=a.model)) if a.live else None,
                        a.model if a.live else "simulated")
        if a.record:
            with open(a.record, "a", encoding="utf-8") as fh:
                fh.writelines(json.dumps(r, sort_keys=True) + "\n" for r in rows)
        print("\n".join(summary_lines(rows)))
        return 0
    if a.cmd == "report":
        try:
            loaded = rep.load(a.paths)
        except rep.ReportError as e:
            print(f"report: {e}", file=sys.stderr)
            return 2
        if not loaded.rows:
            print("report: no rows in " + ", ".join(a.paths), file=sys.stderr)
            return 2
        checked = rep.check(loaded) if a.check else None
        text = (json.dumps(rep.report_json(loaded), indent=2, sort_keys=True) + "\n" if a.format == "json"
                else rep.report_markdown(loaded, checked) if a.format == "markdown"
                else "\n".join(rep.report_lines(loaded)) + "\n")
        if a.out:
            with open(a.out, "w", encoding="utf-8") as fh:
                fh.write(text)
        else:
            print(text, end="")
        if checked:
            n, diffs = checked
            print(f"check: reran {n} simulated rows, {len(diffs)} differ from the record", file=sys.stderr)
            for d in diffs[:20]:
                print(f"  {d}", file=sys.stderr)
            return 1 if diffs else 0
        return 0
    if a.cmd == "controls":
        bad = 0
        for name, c in CONTROLS.items():
            res = run_control(name)
            diffs = check_control(name, res)
            bad += bool(diffs)
            print(f"{'ok ' if not diffs else 'BAD'} {name:<22} {res.mode:<8} {'PASS' if res.passed else 'FAIL'} "
                  f"{grade(res)['label']:<11} searches {res.searches} loaded {res.loaded:>2} schema tokens {res.schema_cost:>6} "
                  f"rules {','.join(res.rules) or '-'}  ({c.about})" + (f" {diffs}" if diffs else ""))
        return 1 if bad else 0

    if a.control:
        res = run_control(a.control)
    else:
        try:
            changes = tuple(sorted(map(parse_change, a.change), key=lambda c: c.step))
            after = CATALOG
            for c in changes:
                after = apply_change(after, c)
            if a.sync == "rebuild" and a.mode != "closure":
                raise ValueError("--sync rebuild needs --mode closure")
        except ValueError as e:
            print(e, file=sys.stderr)
            return 2
        ok, msg = check_ollama(a.model)
        if not ok:
            print(msg, file=sys.stderr)
            return 4
        res = run_scenario(OllamaClient(model=a.model), SCENARIOS[a.scenario], mode=a.mode,
                           read_first=not a.any_producer, changes=changes, sync=a.sync, use_health=not a.no_health,
                           outages=None if a.outage_seed is None else seeded_outages(CATALOG, a.outage_seed))
    print(json.dumps(report_json(res), indent=2) if a.json else "\n".join(report_lines(res)))
    return 0 if res.passed else 1
