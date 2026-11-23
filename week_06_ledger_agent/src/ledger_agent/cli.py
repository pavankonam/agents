"""Command line: list, check, controls, run.

    python3 -m ledger_agent list
    python3 -m ledger_agent check [--model M]
    python3 -m ledger_agent controls
    python3 -m ledger_agent run [--scenario S] [--mode ledger|prompt] [--fake | --control NAME]
                                [--max-rounds N] [--max-turns N] [--model M] [--json] [--record PATH]

Exit codes: 0 pass, 1 fail, 2 usage error, 4 Ollama not ready.
"""

from __future__ import annotations

import argparse
import json
import sys

from .agent import LEDGER, MODES, report_json, report_lines, run_task
from .llm import DEFAULT_MODEL, OllamaClient, check_ollama
from .scenario import SCENARIOS
from .scripted import CONTROLS, check_control, reference_client, run_control


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="ledger_agent")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list", help="list scenarios and their requirements")
    c = sub.add_parser("check", help="is Ollama up and the model pulled")
    c.add_argument("--model", default=DEFAULT_MODEL)
    sub.add_parser("controls", help="run every scripted control and compare with its Expect")
    r = sub.add_parser("run", help="run the worker on a scenario")
    r.add_argument("--scenario", default="release_notes", choices=sorted(SCENARIOS))
    r.add_argument("--mode", default=LEDGER, choices=MODES)
    r.add_argument("--fake", action="store_true", help="scripted reference worker, no Ollama")
    r.add_argument("--control", choices=sorted(CONTROLS), help="run one scripted control")
    r.add_argument("--max-rounds", type=int, default=3)
    r.add_argument("--max-turns", type=int, default=16)
    r.add_argument("--model", default=DEFAULT_MODEL)
    r.add_argument("--json", action="store_true")
    r.add_argument("--record", metavar="PATH", help="append the JSON report as one line")
    return p


def main(argv: list[str] | None = None) -> int:
    try:
        args = build_parser().parse_args(argv)
    except SystemExit as exc:
        return 2 if exc.code else 0
    if args.cmd == "list":
        for s in SCENARIOS.values():
            print(f"{s.name}: {s.title} (reference {s.reference_steps} steps)")
            for r in s.requirements:
                print(f"  {r.id} {r.text} | {r.check.describe() if r.check else 'prompt only'}")
        return 0
    if args.cmd == "check":
        ok, msg = check_ollama(args.model)
        print(msg)
        return 0 if ok else 4
    if args.cmd == "controls":
        bad = 0
        for name, c in CONTROLS.items():
            miss = check_control(name, run_control(name))
            bad += bool(miss)
            print(f"{'OK ' if not miss else 'BAD'} {name} ({c.mode}): {c.note}"
                  + ("" if not miss else " | " + "; ".join(miss)))
        print(f"{len(CONTROLS) - bad}/{len(CONTROLS)} controls as declared")
        return 0 if not bad else 1
    if args.max_rounds < 1 or args.max_turns < 1:
        print("--max-rounds and --max-turns must be at least 1", file=sys.stderr)
        return 2
    if args.control:
        report = run_control(args.control)
    elif args.fake:
        report = run_task(SCENARIOS[args.scenario], reference_client(args.scenario), mode=args.mode,
                          max_turns=args.max_turns, max_rounds=args.max_rounds, model="fake")
    else:
        ok, msg = check_ollama(args.model)
        if not ok:
            print(msg, file=sys.stderr)
            return 4
        report = run_task(SCENARIOS[args.scenario], OllamaClient(args.model), mode=args.mode,
                          max_turns=args.max_turns, max_rounds=args.max_rounds, model=args.model)
    if args.record:
        with open(args.record, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(report_json(report), sort_keys=True) + "\n")
    if args.json:
        print(json.dumps(report_json(report), indent=2, sort_keys=True))
    else:
        print("\n".join(report_lines(report)))
    return 0 if report.passed else 1
