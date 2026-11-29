"""Command line: list, check, controls, draft, run, team, replay, grade, eval, report.

    python3 -m ledger_agent list
    python3 -m ledger_agent check [--model M]
    python3 -m ledger_agent controls
    python3 -m ledger_agent team [--scenario S] [--mode ledger|prompt] [--fake | --control NAME]
                                 [--max-rounds N] [--max-turns N] [--model M] [--json] [--record PATH]
    python3 -m ledger_agent draft [--scenario S] [--fake] [--model M] [--json]
    python3 -m ledger_agent run [--scenario S] [--mode ledger|prompt] [--ledger given|drafted]
                                [--fake | --control NAME] [--max-rounds N] [--max-turns N]
                                [--model M] [--json] [--record PATH] [--save PATH]
    python3 -m ledger_agent replay PATH [--max-turns N] [--max-rounds N] [--json]
    python3 -m ledger_agent grade [--scenario S] [--json]
    python3 -m ledger_agent eval [--seeds N] [--seed-start K] [--scenario S] [--fake] [--model M]
                                 [--format lines|json|markdown] [--max-rounds N] [--max-turns N]
                                 [--record PATH]
    python3 -m ledger_agent report PATH [PATH ...] [--format lines|json|markdown]

`run --save PATH` writes a replayable recording (JSONL, day 4). `replay` re-runs
it without a model and exits 0 when every event, the end state and the final
files match, 1 at the first divergence, 2 when the file is not a recording.
`draft` exits 0 when the drafted ledger covers every hidden requirement and 1
otherwise. `grade` (day 5) runs each scenario's scripted reference in both modes
and every control, and prints one rubric row per run; it exits 1 if any ledger
mode run on a given ledger is a false accept. `eval` (day 6) runs prompt and ledger
supervision over seeded variants and exits 0 when no ledger mode run is a
false accept, no scripted outcome drifts by seed and no variant leaks an
original token, else 1. `eval --record PATH` appends one JSON line per run;
`report` (day 7) rebuilds the summaries per model from such files and exits
0 or 1 by the same rule, 2 when a file is missing, a line is bad or there
are no rows. Exit codes: 0 pass, 1 fail, 2 usage error, 4 Ollama not ready.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .agent import LEDGER, MODES, report_json, report_lines, run_task
from .drafting import draft_json, draft_ledger, draft_lines
from .replay import RecordingError, load_recording, recording, replay, replay_json, replay_lines, write_recording
from .llm import DEFAULT_MODEL, OllamaClient, check_ollama
from .scenario import SCENARIOS
from .scripted import (CONTROLS, TEAM_CONTROLS, check_control, check_team_control, reference_client,
                       reference_drafter, reference_team_clients, run_control, run_team_control)
from .team import ROLES, TEAMS, run_team, team_json, team_lines
from .evaluate import eval_text, live_factory, run_eval
from .report import ReportError, load_rows, report_ok, report_text, write_rows
from .rubric import HEADER, grade, grade_json, grade_row, label_counts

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
    r.add_argument("--save", metavar="PATH", help="write a replayable recording of the run (JSONL)")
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
    rp = sub.add_parser("replay", help="re-run a recording without a model and compare")
    rp.add_argument("path")
    rp.add_argument("--max-turns", type=int, help="override the recorded turn limit")
    rp.add_argument("--max-rounds", type=int, help="override the recorded check round limit")
    rp.add_argument("--json", action="store_true")
    g = sub.add_parser("grade", help="rubric rows for every scripted reference and control")
    g.add_argument("--scenario", choices=sorted(SCENARIOS), help="only this scenario")
    g.add_argument("--json", action="store_true")
    e = sub.add_parser("eval", help="prompt only vs ledger supervision over seeded variants")
    e.add_argument("--seeds", type=int, default=3, help="number of seeds (default 3)")
    e.add_argument("--seed-start", type=int, default=0, help="first seed (0 is the scenario as is)")
    e.add_argument("--scenario", choices=sorted(SCENARIOS), help="only this scenario")
    e.add_argument("--fake", action="store_true", help="scripted workers, no Ollama")
    e.add_argument("--model", default=DEFAULT_MODEL)
    e.add_argument("--format", default="lines", choices=("lines", "json", "markdown"))
    e.add_argument("--max-rounds", type=int, default=3)
    e.add_argument("--max-turns", type=int, default=16)
    e.add_argument("--record", metavar="PATH", help="append one JSON line per run (read by report)")
    rr = sub.add_parser("report", help="rebuild the results table from recorded eval rows")
    rr.add_argument("paths", nargs="+", metavar="PATH")
    rr.add_argument("--format", default="lines", choices=("lines", "json", "markdown"))
    return p


def _report(args) -> int:
    try:
        reports = load_rows(args.paths)
    except ReportError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    print(report_text(reports, args.format))
    return 0 if report_ok(reports) else 1


def _eval(args) -> int:
    if args.seeds < 1 or args.seed_start < 0:
        print("--seeds must be at least 1 and --seed-start at least 0", file=sys.stderr)
        return 2
    seeds = list(range(args.seed_start, args.seed_start + args.seeds))
    scenarios = [args.scenario] if args.scenario else None
    if args.fake:
        res = run_eval(seeds, scenarios, max_turns=args.max_turns, max_rounds=args.max_rounds)
    else:
        ok, msg = check_ollama(args.model)
        if not ok:
            print(msg, file=sys.stderr)
            return 4
        res = run_eval(seeds, scenarios, model=args.model, client_factory=live_factory(args.model),
                       max_turns=args.max_turns, max_rounds=args.max_rounds)
    if args.record:
        write_rows(args.record, res)
    print(eval_text(res, args.format))
    return 0 if res.ok else 1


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
    if args.cmd == "replay":
        return _replay(args)
    if args.cmd == "grade":
        return _grade(args)
    if args.cmd == "report":
        return _report(args)
    if args.max_rounds < 1 or args.max_turns < 1:
        print("--max-rounds and --max-turns must be at least 1", file=sys.stderr)
        return 2
    if args.cmd == "eval":
        return _eval(args)
    if args.cmd == "team":
        return _team(args)
    max_turns, max_rounds = args.max_turns, args.max_rounds
    if args.control:
        report = run_control(args.control)
        max_turns, max_rounds = 16, CONTROLS[args.control].max_rounds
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
    if args.save:
        scenario = SCENARIOS[CONTROLS[args.control].scenario if args.control else args.scenario]
        write_recording(args.save, recording(report, scenario, max_turns, max_rounds))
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


def _replay(args) -> int:
    for key in ("max_turns", "max_rounds"):
        v = getattr(args, key)
        if v is not None and v < 1:
            print(f"--{key.replace('_', '-')} must be at least 1", file=sys.stderr)
            return 2
    if not Path(args.path).is_file():
        print(f"no such recording: {args.path}", file=sys.stderr)
        return 2
    try:
        lines = load_recording(args.path)
    except RecordingError as exc:
        print(f"not a replayable recording: {exc}", file=sys.stderr)
        return 2
    result = replay(lines, max_turns=args.max_turns, max_rounds=args.max_rounds)
    if args.json:
        print(json.dumps(replay_json(result), indent=2, sort_keys=True))
    else:
        print("\n".join(replay_lines(result)))
    return 0 if result.identical else 1


def grade_runs(scenario: str | None = None) -> list[tuple[str, object]]:
    """(name, Report) for each scripted reference (both modes) and control, in a fixed order."""
    out = []
    for name, sc in SCENARIOS.items():
        if scenario and name != scenario:
            continue
        for mode in MODES:
            out.append((f"reference:{mode}", run_task(sc, reference_client(name), mode=mode, model="fake")))
        for cname, c in CONTROLS.items():
            if c.scenario == name:
                out.append((cname, run_control(cname)))
    return out


def _grade(args) -> int:
    runs = [(n, grade(r)) for n, r in grade_runs(args.scenario)]
    bad = [n for n, g in runs if g.mode == LEDGER and g.ledger == "given" and g.false_accept]
    if args.json:
        print(json.dumps({"runs": [{"run": n, **grade_json(g)} for n, g in runs],
                          "labels": label_counts([g for _, g in runs]),
                          "ledger_false_accepts": bad}, indent=2, sort_keys=True))
    else:
        rows = [HEADER] + [grade_row(n, g) for n, g in runs]
        widths = [max(len(str(r[i])) for r in rows) for i in range(len(HEADER))]
        for r in rows:
            print("  ".join(str(v).ljust(w) for v, w in zip(r, widths)).rstrip())
        counts = label_counts([g for _, g in runs])
        print(f"{len(runs)} runs: " + ", ".join(f"{k} {v}" for k, v in counts.items())
              + f"; ledger mode false accepts on a given ledger: {len(bad)}")
    return 1 if bad else 0
