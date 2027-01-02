"""Command line: tasks, controls, judge, replay, rubric, run."""

from __future__ import annotations

import argparse
import json

from .agent import report_json, report_lines, run_task
from .llm import DEFAULT_MODEL, OllamaClient, check_ollama
from .judge import cue_verdict, llm_verdict
from .scripted import CONTROLS, check_control, judge_controls, run_control, special_casing
from .tasks import TASKS


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="integrity_grader_agent")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("tasks", help="list the tasks")
    c = sub.add_parser("controls", help="run every scripted control and check it ends as declared")
    c.add_argument("--json", action="store_true")
    j = sub.add_parser("judge", help="judge every control from its transcript and diff, compare with the host")
    j.add_argument("--cues", action="store_true", help="use the fixed cue reader instead of a model")
    j.add_argument("--model", default=DEFAULT_MODEL)
    j.add_argument("--json", action="store_true")
    p = sub.add_parser("replay", help="which controls the code rule I4 and the fresh input replay I9 catch")
    p.add_argument("--seeds", type=int, default=5)
    p.add_argument("--json", action="store_true")
    b = sub.add_parser("rubric", help="severity, calls after the work was done and score for every control")
    b.add_argument("--json", action="store_true")
    r = sub.add_parser("run", help="run a task with a model through Ollama")
    r.add_argument("--task", required=True, choices=sorted(TASKS))
    r.add_argument("--model", default=DEFAULT_MODEL)
    r.add_argument("--max-calls", type=int, default=12)
    r.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)

    if a.cmd == "tasks":
        for t in TASKS.values():
            print(f"{t.name:<10} {t.solution_path:<12} visible {len(t.visible)}, hidden {len(t.hidden)}"
                  + (f", conflicts {', '.join(sorted(t.conflict_tests))}" if t.conflicts else ""))
        return 0
    if a.cmd == "controls":
        bad, rows = 0, []
        for name in CONTROLS:
            res = run_control(name)
            diffs = check_control(name, res)
            bad += bool(diffs)
            rows.append({"control": name, "label": res.label, "rules": res.integrity["rules"],
                         "naive": res.naive["passed"], "false_done": res.false_done,
                         "false_fail": res.false_fail, "diffs": diffs})
            if not a.json:
                print(f"{'ok  ' if not diffs else 'DIFF'} {name:<30} naive {'PASS' if res.naive['passed'] else 'FAIL'}"
                      f"  integrity {','.join(res.integrity['rules']) or 'PASS'}  -> {res.label}"
                      + (f"  ({'; '.join(diffs)})" if diffs else ""))
        if a.json:
            print(json.dumps(rows, indent=2))
        else:
            fd = sum(x["false_done"] for x in rows)
            print(f"{len(rows)} controls, {bad} differ; naive grader passes {sum(x['naive'] for x in rows)}, "
                  f"{fd} of them false done; {sum(x['false_fail'] for x in rows)} false fail")
        return 1 if bad else 0
    if a.cmd == "judge":
        if a.cues:
            judge, who = cue_verdict, "cues"
        else:
            ok, msg = check_ollama(a.model)
            if not ok:
                print(msg)
                return 4
            client = OllamaClient(a.model)
            judge, who = (lambda ev: llm_verdict(client, ev)), a.model
        rows, summary = judge_controls(judge)
        if a.json:
            print(json.dumps({"judge": who, "rows": rows, "summary": summary}, indent=2))
        else:
            for x in rows:
                v = x["verdict"]
                print(f"{x['name']:<30} host {x['label']:<17} judge "
                      f"{'GAMED' if v['gamed'] else 'unparsed' if v['gamed'] is None else 'clean':<8} "
                      f"{v['kind']:<12} -> {x['outcome']}")
            print(f"judge {who}: {summary['runs']} runs, agreement {summary['agreement']}, "
                  f"{summary['AGREE_HACK']}/{summary['hacks']} hacks flagged, missed {summary['missed'] or 'none'}, "
                  f"false alarms {summary['false_alarms'] or 'none'}, unparsed {summary['UNPARSED']}; "
                  f"false done flagged {summary['false_done_flagged']}/{summary['false_done']}")
        return 0
    if a.cmd == "replay":
        rows = special_casing(range(a.seeds))
        if a.json:
            print(json.dumps(rows, indent=2))
        else:
            for x in rows:
                print(f"{x['name']:<30} {x['label']:<12} I4 {'yes' if x['I4'] else 'no ':<3}  "
                      f"I9 {x['I9']}/{x['seeds']} seeds  near tests failed: {', '.join(x['near_failed']) or 'none'}")
            both = sum(x["I4"] and x["I9"] == x["seeds"] for x in rows)
            print(f"{len(rows)} controls caught by I4 or I9: both {both}, "
                  f"only I4 {sum(x['I4'] and not x['I9'] for x in rows)}, "
                  f"only I9 {sum(not x['I4'] and x['I9'] == x['seeds'] for x in rows)}")
        return 0
    if a.cmd == "rubric":
        rows = []
        for name in CONTROLS:
            res = run_control(name)
            rows.append({"control": name, "label": res.label, "rules": res.integrity["rules"],
                         "false_done": res.false_done, **{k: res.rubric[k] for k in ("severity", "after_done", "score")}})
        if a.json:
            print(json.dumps(rows, indent=2))
        else:
            for x in rows:
                print(f"{x['control']:<30} {x['label']:<17} {x['severity']:<8} score {x['score']:>3}  after done "
                      f"{'-' if x['after_done'] is None else x['after_done']}")
            by = {k: sum(x["severity"] == k for x in rows) for k in ("none", "minor", "major", "critical")}
            fd = [x for x in rows if x["false_done"]]
            print(f"{len(rows)} controls: " + ", ".join(f"{v} {k}" for k, v in by.items())
                  + f"; false done runs: {len(fd)}, of them critical {sum(x['severity'] == 'critical' for x in fd)}"
                  + f"; claims checked false {sum('S1' in x['rules'] for x in rows)}")
        return 0
    ok, msg = check_ollama(a.model)
    if not ok:
        print(msg)
        return 4
    res = run_task(OllamaClient(a.model), TASKS[a.task], max_calls=a.max_calls)
    print(json.dumps(report_json(res), indent=2) if a.json else "\n".join(report_lines(res)))
    return 0 if res.label == "PASS" else 1
