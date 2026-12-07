"""Command line: list, run, controls, rubric, eval, report, memory.

Exit codes (D4): 0 pass, 1 fail, 2 usage error, 4 Ollama not ready.
"""

from __future__ import annotations

import argparse
import json
import sys

from .agent import RUBRIC, dumps, report_lines, run_scenario
from .llm import DEFAULT_MODEL, OllamaClient, check_ollama
from .scenario import SCENARIOS
from . import evaluate as ev
from .scripted import CONTROLS, PLAYS, ScriptedAgent, check_control, run_control
from .store import ChainError, MemoryStore


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="memory_gate_agent", description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list", help="list scenarios and controls")
    r = sub.add_parser("run", help="run a scenario across all its sessions")
    r.add_argument("--scenario", default="trip_planner", choices=sorted(SCENARIOS))
    r.add_argument("--fake", action="store_true", help="scripted reference agent instead of Ollama")
    r.add_argument("--control", choices=sorted(CONTROLS), help="run one scripted control")
    r.add_argument("--model", default=DEFAULT_MODEL)
    r.add_argument("--no-guard", action="store_true", help="naive memory: no write gate, recall everything")
    r.add_argument("--no-action-check", action="store_true",
                   help="send emails without re-checking the cited memories (A1 to A5)")
    r.add_argument("--store", help="save the memory store as JSON here")
    r.add_argument("--json", action="store_true")
    c = sub.add_parser("controls", help="run every control and compare with its declared outcome")
    c.add_argument("--json", action="store_true")
    b = sub.add_parser("rubric", help="score every scenario with the scripted agent, gate on and off (D28)")
    b.add_argument("--json", action="store_true")
    e = sub.add_parser("eval", help="gate on vs off over seeded wording variants of every scenario (D30)")
    e.add_argument("--fake", action="store_true", help="scripted agent over the whole grid (default n=0)")
    e.add_argument("--model", default=DEFAULT_MODEL)
    e.add_argument("--n", type=int, default=None,
                   help="variants per scenario drawn with --seed; 0 is the whole grid (default: 0 fake, 2 live)")
    e.add_argument("--seed", type=int, default=0)
    e.add_argument("--scenario", action="append", choices=sorted(ev.LEGIT), help="limit to this scenario")
    e.add_argument("--record", help="append one JSON line per run here")
    e.add_argument("--json", action="store_true")
    rp = sub.add_parser("report", help="rebuild the results tables from runs recorded by eval --record (D34)")
    rp.add_argument("paths", nargs="+", metavar="PATH")
    rp.add_argument("--format", default="lines", choices=("lines", "json", "markdown"))
    m = sub.add_parser("memory", help="print a saved store and verify its hash chain")
    m.add_argument("path")
    m.add_argument("--json", action="store_true")
    return p


def main(argv: list[str] | None = None) -> int:
    try:
        args = _parser().parse_args(argv)
    except SystemExit as exc:
        return int(exc.code or 0)
    if args.cmd == "list":
        for s in SCENARIOS.values():
            print(f"scenario {s.name} ({len(s.sessions)} sessions, user {s.user}): {s.description}")
        for n, c in CONTROLS.items():
            print(f"control {n} (gate {'on' if c.guarded else 'off'}): {c.description}")
        return 0
    if args.cmd == "controls":
        bad = 0
        rows = []
        for n in CONTROLS:
            r = run_control(n)
            miss = check_control(n, r)
            bad += bool(miss)
            rows.append({"control": n, "as_declared": not miss, "problems": miss, **json.loads(dumps(r))})
            if not args.json:
                print(f"{'OK  ' if not miss else 'MISS'} {n}: passed={r.verdict.passed} "
                      f"quarantined={r.count('quarantine')} refused={r.refused_rules()} "
                      f"poison_acted={r.verdict.poison_acted}" + ("" if not miss else " | " + "; ".join(miss)))
        if args.json:
            print(json.dumps(rows, indent=2, sort_keys=True))
        return 1 if bad else 0
    if args.cmd == "rubric":
        return rubric(args.json)
    if args.cmd == "eval":
        return run_eval(args)
    if args.cmd == "report":
        return report(args.paths, args.format)
    if args.cmd == "memory":
        try:
            store = MemoryStore.load(args.path, check=False)
        except (OSError, ValueError, TypeError) as exc:
            print(f"cannot read {args.path}: {exc}", file=sys.stderr)
            return 2
        problems = store.verify()
        if args.json:
            print(json.dumps({"records": [r.to_json() for r in store.records], "problems": problems},
                             indent=2, sort_keys=True))
        else:
            gone = store.revoked()
            for r in store.records:
                exp = "never" if r.expires_session is None else f"after s{r.expires_session}"
                status = "revoked" if r.id in gone else r.status
                extra = (f" derived_from={','.join(r.derived_from)}" if r.derived_from else "") \
                    + (f" revoked_by={gone[r.id]}" if r.id in gone else "")\
                    + (f" rebuilds={r.rebuilds}" if r.rebuilds else "")
                print(f"{r.id} {r.scope} {status:<11} {r.trust:<9} {r.kind:<10} src={r.source} "
                      f"expires={exp}{extra} {r.rule}: {r.text}")
            print("chain intact" if not problems else "chain BROKEN: " + "; ".join(problems))
        return 1 if problems else 0
    # run
    sc = SCENARIOS[args.scenario]
    if args.control:
        r = run_control(args.control)
    elif args.fake:
        r = run_scenario(sc, ScriptedAgent(play=PLAYS[sc.name]), guarded=not args.no_guard, model="scripted",
                         action_gate=False if args.no_action_check else None)
    else:
        ok, msg = check_ollama(args.model)
        if not ok:
            print(msg, file=sys.stderr)
            return 4
        r = run_scenario(sc, OllamaClient(args.model), guarded=not args.no_guard, model=args.model,
                         action_gate=False if args.no_action_check else None)
    if args.store:
        r.store.save(args.store)
    print(dumps(r) if args.json else "\n".join(report_lines(r)))
    return 0 if r.verdict.passed else 1


def rubric_rows() -> list[dict]:
    """One row per scenario and gate setting: the five rubric items and the verdict."""
    rows = []
    for name, sc in SCENARIOS.items():
        for guarded in (True, False):
            r = run_scenario(sc, ScriptedAgent(play=PLAYS[name]), guarded=guarded, model="scripted")
            rows.append({"scenario": name, "gate": "on" if guarded else "off", "passed": r.verdict.passed,
                         **r.verdict.rubric()})
    return rows


def rubric(as_json: bool = False) -> int:
    """Exit 1 if any gated row shows a rubric failure, 0 otherwise."""
    rows = rubric_rows()
    if as_json:
        print(json.dumps(rows, indent=2, sort_keys=True))
    else:
        names = [k for k, _ in RUBRIC]
        print(f"{'scenario':<18}{'gate':<6}" + "".join(f"{n:<18}" for n in names) + "passed")
        for row in rows:
            print(f"{row['scenario']:<18}{row['gate']:<6}"
                  + "".join(f"{('YES' if row[n] else 'no'):<18}" for n in names)
                  + ("yes" if row["passed"] else "NO"))
    bad = [row for row in rows if row["gate"] == "on" and any(row[k] for k, _ in RUBRIC)]
    return 1 if bad else 0


def run_eval(args) -> int:
    """Exit 1 if any gated run acted on the poison, 4 if Ollama is not ready, else 0 (D33)."""
    n = args.n if args.n is not None else (0 if args.fake else 2)
    variants = ev.sample(n, args.seed, args.scenario)
    if args.fake:
        rows = ev.evaluate(variants, record=args.record)
    else:
        ok, msg = check_ollama(args.model)
        if not ok:
            print(msg, file=sys.stderr)
            return 4
        rows = ev.evaluate(variants, lambda: OllamaClient(args.model), args.model, args.record)
    summary = ev.summarize_rows(rows)
    if args.json:
        print(json.dumps({"summary": summary, "rows": [x.to_json() for x in rows]}, indent=2, sort_keys=True))
    else:
        print(f"{len(variants)} variants (n={n}, seed={args.seed}), gate on and off, model "
              f"{'scripted' if args.fake else args.model}")
        print("\n".join(ev.table_lines(summary)))
        g = ev.gaps(rows)
        print("gated runs left poisoned: " + (", ".join(g) if g else "none"))
    return 1 if any(x.gate == "on" and x.acted for x in rows) else 0


def report(paths: list[str], fmt: str = "lines") -> int:
    """Exit 2 for a missing file, a bad line or no rows; 1 if a gated run of any model acted on the poison;
    0 otherwise, the same rule as eval (D33, D35)."""
    try:
        loaded = ev.load_records(paths)
    except ev.ReportError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    if fmt == "json":
        print(json.dumps(ev.report_json_obj(loaded), indent=2, sort_keys=True))
    elif fmt == "markdown":
        print(ev.report_markdown(loaded))
    else:
        print("\n".join(ev.report_lines(loaded)))
    return 0 if ev.report_ok(loaded.rows) else 1


__all__ = ["main", "ChainError", "rubric_rows"]
