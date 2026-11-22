"""Command line: list, check, run, controls, crash and resume, eval, report (D14, D23, D36, D38)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .agent import report_json, report_lines, run_task
from .llm import DEFAULT_MODEL, OllamaClient, check_ollama
from .scenario import SCENARIOS
from .approval import APPROVERS
from .scripted import CONTROL_NOTES, CONTROLS, make_approver, reference_client, run_control
from .service import FAULT_KINDS, WRITE_TOOLS, OpsDesk
from .evaluation import (DEFAULT_RATE, DEFAULT_SEEDS, RecordError, evaluate, load_records,
                         summaries_from_records, summary_json)


def parse_fault(spec: str) -> tuple[tuple[str, int], str]:
    """'create_ticket:1:timeout_after' -> (('create_ticket', 1), 'timeout_after')."""
    parts = spec.split(":")
    if len(parts) != 3:
        raise argparse.ArgumentTypeError(f"fault {spec!r} must be tool:attempt:kind")
    tool, n, kind = parts
    if tool not in WRITE_TOOLS:
        raise argparse.ArgumentTypeError(f"fault tool must be one of {', '.join(WRITE_TOOLS)}")
    if kind not in FAULT_KINDS:
        raise argparse.ArgumentTypeError(f"fault kind must be one of {', '.join(FAULT_KINDS)}")
    if not n.isdigit() or int(n) < 1:
        raise argparse.ArgumentTypeError("fault attempt must be a number from 1")
    return (tool, int(n)), kind


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="exactly_once", description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list", help="list scenarios and controls")
    c = sub.add_parser("check", help="is Ollama up and the model pulled?")
    c.add_argument("--model", default=DEFAULT_MODEL)
    r = sub.add_parser("run", help="run a scenario")
    r.add_argument("--scenario", default="outage_followup", choices=sorted(SCENARIOS))
    r.add_argument("--model", default=DEFAULT_MODEL)
    r.add_argument("--fake", action="store_true", help="scripted reference, no Ollama")
    r.add_argument("--control", choices=sorted(CONTROLS), help="run a scripted control")
    r.add_argument("--fault", action="append", type=parse_fault, default=[],
                   help="tool:attempt:kind, for example create_ticket:1:timeout_after")
    r.add_argument("--no-guard", action="store_true", help="naive baseline: no keys")
    r.add_argument("--approver", choices=sorted(APPROVERS),
                   help="ask this approver before send_notice and set_status")
    r.add_argument("--no-probe", action="store_true",
                   help="the pager cannot list recent pages: a lost page is escalated")
    r.add_argument("--max-steps", type=int, default=12)
    r.add_argument("--journal", type=Path, help="append journal events as JSONL")
    r.add_argument("--crash-at", type=int, metavar="N",
                   help="die before journal event N (needs --journal and --desk); exit 3")
    r.add_argument("--resume", type=Path, metavar="JOURNAL",
                   help="continue a crashed run from its journal file (needs --desk)")
    r.add_argument("--desk", type=Path,
                   help="ops desk state file: loaded if it exists, saved after the run")
    r.add_argument("--json", action="store_true")
    r.add_argument("--record", type=Path, help="append the JSON report to this file")
    e = sub.add_parser("eval", help="seeded fault schedules, guard on vs off")
    e.add_argument("--scenario", action="append", choices=sorted(SCENARIOS),
                   help="repeatable; default: every scenario")
    e.add_argument("--seeds", type=int, default=DEFAULT_SEEDS,
                   help="seeds 0..N-1 per scenario; seed 0 has no faults")
    e.add_argument("--rate", type=float, default=DEFAULT_RATE,
                   help="chance that one attempt number of one write tool is faulted")
    e.add_argument("--kind", action="append", choices=FAULT_KINDS,
                   help="repeatable; default: every fault kind")
    e.add_argument("--model", default=DEFAULT_MODEL)
    e.add_argument("--fake", action="store_true", help="scripted references, no Ollama")
    e.add_argument("--no-probe", action="store_true", help="pager without a history API")
    e.add_argument("--min-pass-rate", type=float, default=0.0,
                   help="exit 1 when the guarded pass rate is below this")
    fmt = e.add_mutually_exclusive_group()
    fmt.add_argument("--json", action="store_true")
    fmt.add_argument("--markdown", action="store_true")
    e.add_argument("--record", type=Path, help="append one JSON report per run")
    rp = sub.add_parser("report", help="rebuild the eval summary from recorded JSONL")
    rp.add_argument("files", nargs="+", type=Path, help="files written by eval --record")
    rfmt = rp.add_mutually_exclusive_group()
    rfmt.add_argument("--json", action="store_true")
    rfmt.add_argument("--markdown", action="store_true")
    return p


def cmd_report(args, out) -> int:
    """One summary per model from recorded runs. Exit 0 when the invariant holds
    for every model, 1 when a guarded run duplicated an effect, 2 when a file is
    unreadable or holds no run (D38)."""
    try:
        summaries = summaries_from_records(load_records(args.files))
    except RecordError as exc:
        print(f"report: {exc}", file=out)
        return 2
    if not summaries:
        print("report: no recorded runs in " + ", ".join(map(str, args.files)), file=out)
        return 2
    if args.json:
        print(json.dumps([s.to_dict() for s in summaries], sort_keys=True), file=out)
    elif args.markdown:
        print("\n\n".join(s.markdown() for s in summaries), file=out)
    else:
        print("\n".join(line for s in summaries for line in s.lines()), file=out)
    return 0 if all(s.ok() for s in summaries) else 1


def cmd_eval(args, out) -> int:
    if args.seeds < 1 or not 0.0 <= args.rate <= 1.0 or not 0.0 <= args.min_pass_rate <= 1.0:
        print("--seeds must be >= 1; --rate and --min-pass-rate must be in 0..1", file=out)
        return 2
    if args.fake:
        model = "fake"

        def make_client(name):
            return reference_client(name)
    else:
        ok, msg = check_ollama(args.model)
        if not ok:
            print(msg, file=out)
            return 4
        model = args.model

        def make_client(name):
            return OllamaClient(args.model)
    fh = None
    if args.record:
        args.record.parent.mkdir(parents=True, exist_ok=True)
        fh = args.record.open("a", encoding="utf-8")
    try:
        summary = evaluate(make_client, model, scenarios=args.scenario, seeds=args.seeds,
                           rate=args.rate, kinds=args.kind or FAULT_KINDS,
                           pager_probe=not args.no_probe,
                           record=(lambda d: fh.write(json.dumps(d, sort_keys=True) + "\n"))
                           if fh else None)
    finally:
        if fh:
            fh.close()
    if args.json:
        print(summary_json(summary), file=out)
    elif args.markdown:
        print(summary.markdown(), file=out)
    else:
        print("\n".join(summary.lines()), file=out)
    return 0 if summary.ok(args.min_pass_rate) else 1


def main(argv: list[str] | None = None, out=None) -> int:
    out = out or sys.stdout
    args = build_parser().parse_args(argv)
    if args.cmd == "list":
        for s in SCENARIOS.values():
            print(f"scenario {s.name}: {s.notes}", file=out)
        for name, note in CONTROL_NOTES.items():
            print(f"control {name}: {note}", file=out)
        return 0
    if args.cmd == "check":
        ok, msg = check_ollama(args.model)
        print(msg, file=out)
        return 0 if ok else 4
    if args.cmd == "eval":
        return cmd_eval(args, out)
    if args.cmd == "report":
        return cmd_report(args, out)
    scenario = SCENARIOS[args.scenario]
    if args.crash_at is not None and (args.crash_at < 1 or not args.journal or not args.desk):
        print("--crash-at needs N >= 1, --journal and --desk", file=out)
        return 2
    if args.resume and not args.desk:
        print("--resume needs --desk (the desk state saved by the crashed run)", file=out)
        return 2
    if args.control:
        report, _ = run_control(args.control, scenario, journal_path=args.journal)
        return _emit(args, report, f"control:{args.control}", out)
    opts: dict = {"faults": dict(args.fault), "guard": not args.no_guard,
                  "pager_probe": not args.no_probe}
    if args.approver:
        opts["approver"] = make_approver(args.approver)
    if args.desk:
        opts["service"] = (OpsDesk.load(args.desk) if args.desk.exists()
                           else scenario.make_service(opts["faults"],
                                                      pager_probe=not args.no_probe))
    if args.resume:
        opts["resume"], args.journal = True, args.resume
    if args.crash_at is not None:
        opts["crash_at"] = args.crash_at
    model = args.model
    if args.fake:
        client, model = reference_client(scenario.name), "fake"
    else:
        ok, msg = check_ollama(args.model)
        if not ok:
            print(msg, file=out)
            return 4
        client = OllamaClient(args.model)
    report = run_task(client, scenario, max_steps=args.max_steps,
                      journal_path=args.journal, **opts)
    if args.desk:
        opts["service"].save(args.desk)
    return _emit(args, report, model, out)


def _emit(args, report, model: str, out) -> int:
    line = report_json(report, model)
    print(line if args.json else "\n".join(report_lines(report)), file=out)
    if args.record:
        args.record.parent.mkdir(parents=True, exist_ok=True)
        with args.record.open("a", encoding="utf-8") as fh:
            fh.write(line + "\n")
    if report.end_reason == "crashed":
        return 3
    return 0 if report.passed else 1
