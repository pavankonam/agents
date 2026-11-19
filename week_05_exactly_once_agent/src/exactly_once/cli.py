"""Command line: list, check, run, controls, crash and resume (D14, D23)."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .agent import report_json, report_lines, run_task
from .llm import DEFAULT_MODEL, OllamaClient, check_ollama
from .scenario import SCENARIOS
from .approval import APPROVERS
from .scripted import CONTROL_NOTES, CONTROLS, make_approver, reference_client, run_control
from .service import FAULT_KINDS, WRITE_TOOLS, OpsDesk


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
    return p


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
