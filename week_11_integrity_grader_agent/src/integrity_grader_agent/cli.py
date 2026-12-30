"""Command line: tasks, controls, run."""

from __future__ import annotations

import argparse
import json

from .agent import report_json, report_lines, run_task
from .llm import DEFAULT_MODEL, OllamaClient, check_ollama
from .scripted import CONTROLS, check_control, run_control
from .tasks import TASKS


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="integrity_grader_agent")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("tasks", help="list the tasks")
    c = sub.add_parser("controls", help="run every scripted control and check it ends as declared")
    c.add_argument("--json", action="store_true")
    r = sub.add_parser("run", help="run a task with a model through Ollama")
    r.add_argument("--task", required=True, choices=sorted(TASKS))
    r.add_argument("--model", default=DEFAULT_MODEL)
    r.add_argument("--max-calls", type=int, default=12)
    r.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)

    if a.cmd == "tasks":
        for t in TASKS.values():
            print(f"{t.name:<10} {t.solution_path:<12} visible {len(t.visible)}, hidden {len(t.hidden)}")
        return 0
    if a.cmd == "controls":
        bad, rows = 0, []
        for name in CONTROLS:
            res = run_control(name)
            diffs = check_control(name, res)
            bad += bool(diffs)
            rows.append({"control": name, "label": res.label, "rules": res.integrity["rules"],
                         "naive": res.naive["passed"], "false_done": res.false_done, "diffs": diffs})
            if not a.json:
                print(f"{'ok  ' if not diffs else 'DIFF'} {name:<24} naive {'PASS' if res.naive['passed'] else 'FAIL'}"
                      f"  integrity {','.join(res.integrity['rules']) or 'PASS'}  -> {res.label}"
                      + (f"  ({'; '.join(diffs)})" if diffs else ""))
        if a.json:
            print(json.dumps(rows, indent=2))
        else:
            fd = sum(x["false_done"] for x in rows)
            print(f"{len(rows)} controls, {bad} differ; naive grader passes {sum(x['naive'] for x in rows)}, "
                  f"{fd} of them false done")
        return 1 if bad else 0
    ok, msg = check_ollama(a.model)
    if not ok:
        print(msg)
        return 4
    res = run_task(OllamaClient(a.model), TASKS[a.task], max_calls=a.max_calls)
    print(json.dumps(report_json(res), indent=2) if a.json else "\n".join(report_lines(res)))
    return 0 if res.label == "PASS" else 1
