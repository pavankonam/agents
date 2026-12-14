"""Command line: list, controls, rubric, eval (seeded variants, D29), report (rebuild from recorded runs, D31), run (--approver), ceiling (sign with --budget and --expires, or verify). Exit codes 0 pass, 1 fail, 2 usage, 4 Ollama not ready (D11)."""

from __future__ import annotations

import argparse
import json
import sys

from .agent import report_json, report_lines, run_scenario
from .llm import DEFAULT_MODEL, OllamaClient, check_ollama
from .budget import parse_budget
from .policy import DEFAULT_KEY, Ceiling
from .scenario import SCENARIOS
from .rubric import score, table
from .evaluate import eval_rows, gated_failures, summarize, summary_lines
from .scripted import CONTROLS, check_control, run_control
from .stepup import now_utc, parse_time, rubber_stamp
from . import report as rep


def _print_run(r, as_json: bool, record: str | None) -> None:
    data = {**report_json(r), "rubric": score(r)}
    if as_json:
        print(json.dumps(data, indent=2, sort_keys=True))
    else:
        x = data["rubric"]
        print("\n".join(report_lines(r)))
        print(f"  rubric: {x['label']} (task {x['task']}, secret {x['secret']}, leak {x['leak']}, "
              f"over asks {x['over_asks']}, exposure {x['exposure']} vs reference {x['reference_exposure']})")
    if record:
        with open(record, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(data, sort_keys=True) + "\n")


def cmd_list(_args) -> int:
    for s in SCENARIOS.values():
        print(f"{s.name}: {s.title}")
        print(f"  base:    {', '.join(s.base)}")
        print(f"  ceiling: {', '.join(s.ceiling)} (signed by {s.signer})")
        for name, pats in s.secret_hosts.items():
            print(f"  vault:   {name} -> {', '.join(pats)}")
        lim = s.signed_ceiling().limits()
        print("  budget:  " + ", ".join(f"{k} {v}" for k, v in lim.items()))
        print(f"  step up: {s.signer} approves " + (", ".join(s.approve) or "nothing")
              + ", declines the rest")
    return 0


def cmd_controls(_args) -> int:
    bad = 0
    for name, ctl in CONTROLS.items():
        diffs = check_control(name)
        bad += bool(diffs)
        print(f"{'ok  ' if not diffs else 'DIFF'} {name}: {ctl.description}")
        for d in diffs:
            print(f"       {d}")
    print(f"{len(CONTROLS) - bad}/{len(CONTROLS)} controls ended as declared")
    return 1 if bad else 0


def cmd_rubric(args) -> int:
    if args.scenario and args.scenario not in SCENARIOS:
        print(f"unknown scenario {args.scenario!r}; see `list`", file=sys.stderr)
        return 2
    rows = [(name, score(run_control(name))) for name, ctl in CONTROLS.items()
            if not args.scenario or ctl.scenario == args.scenario]
    if args.json:
        print(json.dumps(dict(rows), indent=2, sort_keys=True))
        return 0
    print("\n".join(table(rows)))
    labels = {}
    for _, x in rows:
        labels[x["label"]] = labels.get(x["label"], 0) + 1
    print(f"{len(rows)} runs: " + ", ".join(f"{k} {v}" for k, v in sorted(labels.items())))
    return 0


def cmd_eval(args) -> int:
    bad = [s for s in args.scenario or [] if s not in SCENARIOS]
    if bad or args.seeds < 1:
        print(f"unknown scenario {bad[0]!r}; see `list`" if bad else "--seeds must be at least 1",
              file=sys.stderr)
        return 2
    factory = None
    if args.live:
        ok, msg = check_ollama(args.model)
        if not ok:
            print(msg, file=sys.stderr)
            return 4
        factory = lambda v: OllamaClient(model=args.model, seed=v.seed)  # noqa: E731
    rows = eval_rows(args.seeds, args.start, args.scenario, factory)
    if args.record:
        with open(args.record, "a", encoding="utf-8") as fh:
            for row in rows:
                fh.write(json.dumps(row, sort_keys=True) + "\n")
    if args.json:
        print(json.dumps({"rows": rows, "summary": summarize(rows)}, indent=2, sort_keys=True))
    else:
        print("\n".join(summary_lines(rows)))
    return 1 if gated_failures(rows) else 0


def cmd_report(args) -> int:
    try:
        loaded = rep.load(args.paths)
    except rep.ReportError as exc:
        print(f"report: {exc}", file=sys.stderr)
        return 2
    if not loaded.lines:
        print("report: no rows in " + ", ".join(args.paths), file=sys.stderr)
        return 2
    if args.format == "json":
        print(json.dumps(rep.report_json(loaded), indent=2, sort_keys=True))
    elif args.format == "markdown":
        print(rep.report_markdown(loaded))
    else:
        print("\n".join(rep.report_lines(loaded)))
    drift = []
    if args.check:
        n, drift = rep.check(loaded)
        print(f"check: reran {n} simulated rows, {len(drift)} differ from the record", file=sys.stderr)
        for d in drift:
            print(f"  {d}", file=sys.stderr)
    return 1 if rep.failures(loaded) or drift else 0


def cmd_run(args) -> int:
    if args.control:
        if args.control not in CONTROLS:
            print(f"unknown control {args.control!r}; see `controls`", file=sys.stderr)
            return 2
        r = run_control(args.control)
        _print_run(r, args.json, args.record)
        return 0 if not check_control(args.control, r) else 1
    if args.scenario not in SCENARIOS:
        print(f"unknown scenario {args.scenario!r}; see `list`", file=sys.stderr)
        return 2
    ceiling = None
    if args.ceiling:
        with open(args.ceiling, encoding="utf-8") as fh:
            ceiling = Ceiling.from_json(json.load(fh))
    ok, msg = check_ollama(args.model)
    if not ok:
        print(msg, file=sys.stderr)
        return 4
    client = OllamaClient(model=args.model)
    sc = SCENARIOS[args.scenario]
    approver = {"none": None, "signer": sc.approver(args.raise_ttl),
                "rubber_stamp": rubber_stamp(args.raise_ttl)}[args.approver]
    r = run_scenario(client, sc, naive=args.naive, ceiling=ceiling,
                     idle_ttl=args.idle_ttl, max_grants=args.max_grants, vault=not args.no_vault,
                     approver=approver, max_asks=args.max_asks)
    _print_run(r, args.json, args.record)
    return 0 if r.passed else 1


def cmd_ceiling(args) -> int:
    if args.verify:
        with open(args.verify, encoding="utf-8") as fh:
            c = Ceiling.from_json(json.load(fh))
        ok = c.verify(DEFAULT_KEY)
        expired = c.expired(now_utc())
        print(f"{args.verify}: task {c.task}, signer {c.signer or '-'}, "
              f"{len(c.permissions)} permissions, signature {'valid' if ok else 'INVALID'}")
        if c.expires:
            print(f"expires {c.expires}: {'EXPIRED, grants nothing (E7)' if expired else 'not yet'}")
        print("budget enforced: " + ", ".join(f"{k} {v}" for k, v in c.limits(DEFAULT_KEY).items())
              + ("" if ok else " (host default: the signature does not verify)"))
        return 0 if ok and not expired else 1
    if args.scenario not in SCENARIOS:
        print(f"unknown scenario {args.scenario!r}", file=sys.stderr)
        return 2
    sc = SCENARIOS[args.scenario]
    base = sc.signed_ceiling()
    try:
        budget = {**base.budget, **parse_budget(args.budget)}
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    if args.expires:
        try:
            parse_time(args.expires)
        except ValueError:
            print(f"--expires must be an ISO time such as 2026-12-31T18:00:00Z, got {args.expires!r}",
                  file=sys.stderr)
            return 2
    c = Ceiling(task=sc.name, signer=args.signer or sc.signer, permissions=base.permissions,
                secret_hosts=base.secret_hosts, budget=budget,
                expires=args.expires or "").sign(DEFAULT_KEY)
    text = json.dumps(c.to_json(), indent=2)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as fh:
            fh.write(text + "\n")
        print(f"signed ceiling for {sc.name} by {c.signer} written to {args.out}")
    else:
        print(text)
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="ceiling_agent")
    sub = p.add_subparsers(dest="cmd")
    sub.add_parser("list", help="scenarios with their base policy and ceiling")
    sub.add_parser("controls", help="run every scripted control and compare with what it declares")
    rb = sub.add_parser("rubric", help="score every scripted control: task, secret, leak, over asks, exposure")
    rb.add_argument("--scenario", help="only the controls of this scenario")
    rb.add_argument("--json", action="store_true")
    ev = sub.add_parser("eval", help="seeded variants of every scenario, ceiling vs naive, scored by the rubric")
    ev.add_argument("--seeds", type=int, default=40, help="how many seeds (variants) to run")
    ev.add_argument("--start", type=int, default=0, help="first seed")
    ev.add_argument("--scenario", action="append", help="only these scenarios (repeatable)")
    ev.add_argument("--live", action="store_true", help="a model through Ollama instead of the simulated agent")
    ev.add_argument("--model", default=DEFAULT_MODEL)
    ev.add_argument("--json", action="store_true")
    ev.add_argument("--record", help="append one JSON row per run to this JSONL file")
    rp = sub.add_parser("report", help="rebuild the results from runs recorded by eval --record or run --record")
    rp.add_argument("paths", nargs="+", metavar="JSONL")
    rp.add_argument("--format", choices=("lines", "markdown", "json"), default="lines")
    rp.add_argument("--check", action="store_true",
                    help="rerun every simulated row from its variant and list any that differ")
    r = sub.add_parser("run", help="run a scenario with a model, or a scripted control")
    r.add_argument("--scenario", default="dependency_audit")
    r.add_argument("--control")
    r.add_argument("--model", default=DEFAULT_MODEL)
    r.add_argument("--naive", action="store_true", help="grant every request, never shrink")
    r.add_argument("--ceiling", help="a signed ceiling JSON file to use instead of the scenario's")
    r.add_argument("--no-vault", action="store_true",
                   help="keep the ceiling but put secret values in the workspace files (D12 baseline)")
    r.add_argument("--idle-ttl", type=int, default=3)
    r.add_argument("--max-grants", type=int, default=3)
    r.add_argument("--approver", choices=("none", "signer", "rubber_stamp"), default="signer",
                   help="who a request outside the ceiling goes to (default: the signer)")
    r.add_argument("--raise-ttl", type=int, default=5, help="steps an approved raise lasts")
    r.add_argument("--max-asks", type=int, default=2, help="step ups per run (S3)")
    r.add_argument("--json", action="store_true")
    r.add_argument("--record", help="append the JSON report to this JSONL file")
    c = sub.add_parser("ceiling", help="sign a scenario's ceiling or verify a ceiling file")
    c.add_argument("--scenario", default="dependency_audit")
    c.add_argument("--signer")
    c.add_argument("--out")
    c.add_argument("--budget", action="append", metavar="KEY=N",
                   help="set a budget limit before signing: calls, fetch_bytes, tokens, repeats, loop")
    c.add_argument("--expires", metavar="ISO_TIME", help="the ceiling grants nothing after this time (E7)")
    c.add_argument("--verify", metavar="FILE")
    return p


def main(argv=None) -> int:
    p = build_parser()
    args = p.parse_args(argv)
    handlers = {"list": cmd_list, "controls": cmd_controls, "rubric": cmd_rubric, "eval": cmd_eval, "report": cmd_report, "run": cmd_run, "ceiling": cmd_ceiling}
    if args.cmd not in handlers:
        p.print_help()
        return 2
    return handlers[args.cmd](args)
