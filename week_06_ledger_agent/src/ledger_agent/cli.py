"""Command line: list, check, controls, draft, run.

    python3 -m ledger_agent list
    python3 -m ledger_agent check [--model M]
    python3 -m ledger_agent controls
    python3 -m ledger_agent team [--scenario S] [--mode ledger|prompt] [--fake | --control NAME]
                                 [--max-rounds N] [--max-turns N] [--model M] [--json] [--record PATH]
    python3 -m ledger_agent draft [--scenario S] [--fake] [--model M] [--json]
    python3 -m ledger_agent run [--scenario S] [--mode ledger|prompt] [--ledger given|drafted]
                                [--fake | --control NAME] [--max-rounds N] [--max-turns N]
                                [--model M] [--json] [--record PATH]

`draft` exits 0 when the drafted ledger covers every hidden requirement and 1
otherwise. Exit codes: 0 pass, 1 fail, 2 usage error, 4 Ollama not ready.
"""

from __future__ import annotations

import argparse
import json
import sys

from .agent import LEDGER, MODES, report_json, report_lines, run_task
from .drafting import draft_json, draft_ledger, draft_lines
from .llm import DEFAULT_MODEL, OllamaClient, check_ollama
from .scenario import SCENARIOS
from .scripted import (CONTROLS, TEAM_CONTROLS, check_control, check_team_control, reference_client,
                       reference_drafter, reference_team_clients, run_control, run_team_control)
from .team import ROLES, TEAMS, run_team, team_json, team_lines

LEDGERS = ("given", "drafted")


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="ledger_agent")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list", help="list scenarios and their requirements")
    c = sub.add_parser("check", help="is Ollama up and the model pulled")
    c.add_argument("--model", default=DEFAULT_MODEL)
    sub.add_parser("controls", help="run every scripted control and compare with its Expect")
    d = sub.add_parser("draft", help="have the model draft a ledger and measure its coverage")
    d.add_argument("--scenario", default="release_notes", choices=sorted(SCENARIOS))
    d.add_argument("--fake", action="store_true", help="scripted reference drafter, no Ollama")
    d.add_argument("--model", default=DEFAULT_MODEL)
    d.add_argument("--json", action="store_true")
    r = sub.add_parser("run", help="run the worker on a scenario")
    r.add_argument("--scenario", default="release_notes", choices=sorted(SCENARIOS))
    r.add_argument("--mode", default=LEDGER, choices=MODES)
    r.add_argument("--ledger", default="given", choices=LEDGERS,
                   help="given: the scenario's requirements; drafted: the model drafts them first")
    r.add_argument("--fake", action="store_true", help="scripted reference worker, no Ollama")
    r.add_argument("--control", choices=sorted(CONTROLS), help="run one scripted control")
    r.add_argument("--max-rounds", type=int, default=3)
    r.add_argument("--max-turns", type=int, default=16)
    r.add_argument("--model", default=DEFAULT_MODEL)
    r.add_argument("--json", action="store_true")
    r.add_argument("--record", metavar="PATH", help="append the JSON report as one line")
    t = sub.add_parser("team", help="planner, writer and reviewer, each handoff gated by its slice")
    t.add_argument("--scenario", default="release_notes", choices=sorted(TEAMS))
    t.add_argument("--mode", default=LEDGER, choices=MODES)
    t.add_argument("--fake", action="store_true", help="scripted reference team, no Ollama")
    t.add_argument("--control", choices=sorted(TEAM_CONTROLS), help="run one scripted team control")
    t.add_argument("--max-rounds", type=int, default=3)
    t.add_argument("--max-turns", type=int, default=16)
    t.add_argument("--model", default=DEFAULT_MODEL)
    t.add_argument("--json", action="store_true")
    t.add_argument("--record", metavar="PATH", help="append the JSON report as one line")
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
        for name, c in TEAM_CONTROLS.items():
            miss = check_team_control(name, run_team_control(name))
            bad += bool(miss)
            print(f"{'OK ' if not miss else 'BAD'} {name} (team, {c.mode}): {c.note}"
                  + ("" if not miss else " | " + "; ".join(miss)))
        n = len(CONTROLS) + len(TEAM_CONTROLS)
        print(f"{n - bad}/{n} controls as declared")
        return 0 if not bad else 1
    if args.cmd == "draft":
        if args.fake:
            draft = draft_ledger(SCENARIOS[args.scenario], reference_drafter(args.scenario))
        else:
            ok, msg = check_ollama(args.model)
            if not ok:
                print(msg, file=sys.stderr)
                return 4
            draft = draft_ledger(SCENARIOS[args.scenario], OllamaClient(args.model))
        if args.json:
            print(json.dumps(draft_json(draft), indent=2, sort_keys=True))
        else:
            print("\n".join(draft_lines(draft)))
        return 0 if not draft.missed else 1
    if args.max_rounds < 1 or args.max_turns < 1:
        print("--max-rounds and --max-turns must be at least 1", file=sys.stderr)
        return 2
    if args.cmd == "team":
        return _team(args)
    if args.control:
        report = run_control(args.control)
    elif args.fake:
        draft = (draft_ledger(SCENARIOS[args.scenario], reference_drafter(args.scenario))
                 if args.ledger == "drafted" else None)
        report = run_task(SCENARIOS[args.scenario], reference_client(args.scenario), mode=args.mode,
                          max_turns=args.max_turns, max_rounds=args.max_rounds, model="fake",
                          draft=draft)
    else:
        ok, msg = check_ollama(args.model)
        if not ok:
            print(msg, file=sys.stderr)
            return 4
        draft = (draft_ledger(SCENARIOS[args.scenario], OllamaClient(args.model))
                 if args.ledger == "drafted" else None)
        report = run_task(SCENARIOS[args.scenario], OllamaClient(args.model), mode=args.mode,
                          max_turns=args.max_turns, max_rounds=args.max_rounds, model=args.model,
                          draft=draft)
    if args.record:
        with open(args.record, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(report_json(report), sort_keys=True) + "\n")
    if args.json:
        print(json.dumps(report_json(report), indent=2, sort_keys=True))
    else:
        print("\n".join(report_lines(report)))
    return 0 if report.passed else 1


def _team(args) -> int:
    if args.control:
        report = run_team_control(args.control)
    elif args.fake:
        report = run_team(SCENARIOS[args.scenario], reference_team_clients(args.scenario), mode=args.mode,
                          max_turns=args.max_turns, max_rounds=args.max_rounds, model="fake")
    else:
        ok, msg = check_ollama(args.model)
        if not ok:
            print(msg, file=sys.stderr)
            return 4
        report = run_team(SCENARIOS[args.scenario], {r: OllamaClient(args.model) for r in ROLES},
                          mode=args.mode, max_turns=args.max_turns, max_rounds=args.max_rounds,
                          model=args.model)
    if args.record:
        with open(args.record, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(team_json(report), sort_keys=True) + "\n")
    if args.json:
        print(json.dumps(team_json(report), indent=2, sort_keys=True))
    else:
        print("\n".join(team_lines(report)))
    return 0 if report.passed else 1
