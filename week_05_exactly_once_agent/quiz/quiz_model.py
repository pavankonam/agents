"""Quiz the agent through Ollama: do the follow up task, with and without faults.

    python3 quiz/quiz_model.py --fake               # scripted runs, no Ollama
    python3 quiz/quiz_model.py [--model M] [--record PATH]

A run passes when the agent called finish and the ops desk's effect list holds
every expected write exactly once and nothing else (D10, D11). The model's
words and the journal never decide it.

Live mode runs the model on outage_followup three times: with no faults, with
create_ticket's first reply lost after commit, and with send_notice's first
call lost before commit, and with an auto approver on send_notice and
set_status while send_notice's first reply is lost after commit (the retry
must reuse the one approval, D18). A fifth plan crashes the run before
journal event 9 and resumes it with a fresh model context from the journal
file on the same desk (D20 to D23); the resumed run is the one judged. The
guard (idempotency keys and the journal) is on. A sixth plan runs sev1_page,
where the page goes to a pager without idempotency keys and its first reply
is lost after it landed: the executor must read the pager back and not page
twice (D25 to D27). Day 5 adds two plans on the new scenarios:
rollback_announce with the resolved status reply lost after commit (the
status chain must still land once each and in order) and team_handoff with
the second ticket's create reply lost after commit (both new ids must reach
the comment and the notice, D29, D30). Every report carries the rubric line
(completion, exactly once, unknowns surfaced, steps over the reference, D31);
only the verdict decides pass or fail.

Day 6 adds one eval check (D36): every scenario on seeded fault schedules
(seed 0 clean), guard on and off. It passes when the guard produced no
duplicated effect on any seed. In --fake mode it runs 10 seeds and the
naive baseline must also show at least one duplicate (the faults are real);
live mode runs 3 seeds of outage_followup with the model, guard on and off.

Day 7 adds a report round trip check (D38): the eval's runs are kept as the
JSON lines `eval --record` writes, rebuilt with summaries_from_records (what
`report` uses), and the rebuilt summary must equal the live one field for
field.

--fake runs the scripted reference on the same six plans (all must
pass with every effect once) and then every control in scripted.CONTROLS,
which must end exactly as its Expect says: passed, end reason, deduped,
retries, replayed, unknown and the number of duplicated effects (D13). The
two unguarded controls must fail with a duplicate, which shows the faults
are real and the guard is what prevents them. Crash controls are resumed
from their journal and judged on the resumed run.

--record PATH appends one JSON report per run.

Exit codes: 0 all pass, 1 some failed, 4 Ollama not ready.
"""

from __future__ import annotations

import argparse
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from exactly_once.agent import crash_and_resume, report_json, report_lines, run_task  # noqa: E402
from exactly_once.llm import DEFAULT_MODEL, OllamaClient, check_ollama  # noqa: E402
from exactly_once.scenario import SCENARIOS  # noqa: E402
from exactly_once.scripted import CONTROLS, make_approver, reference_client, run_control  # noqa: E402
from exactly_once.service import TIMEOUT_AFTER, TIMEOUT_BEFORE  # noqa: E402
import json  # noqa: E402
from exactly_once.evaluation import evaluate, summaries_from_records  # noqa: E402

FAULT_PLANS = {
    "no_faults": {},
    "create_lost_after_commit": {("create_ticket", 1): TIMEOUT_AFTER},
    "notice_lost_before_commit": {("send_notice", 1): TIMEOUT_BEFORE},
    "approved_notice_lost_after_commit": {("send_notice", 1): TIMEOUT_AFTER},
}
APPROVED_PLANS = {"approved_notice_lost_after_commit": "auto"}
CRASH_PLANS = {"crash_before_event_9": 9}  # in the reference: notice applied, not journalled
PAGE_PLANS = {"page_lost_after_commit": {("page_oncall", 1): TIMEOUT_AFTER}}
SCENARIO_PLANS = {  # day 5: plan -> (scenario, faults)
    "rollback_resolved_lost": ("rollback_announce", {("set_status", 2): TIMEOUT_AFTER}),
    "handoff_second_create_lost": ("team_handoff", {("create_ticket", 2): TIMEOUT_AFTER}),
}
PLANS = list(FAULT_PLANS) + list(CRASH_PLANS) + list(PAGE_PLANS) + list(SCENARIO_PLANS)
PLAN_SCENARIO = {plan: "sev1_page" for plan in PAGE_PLANS}
PLAN_SCENARIO.update({plan: sc for plan, (sc, _) in SCENARIO_PLANS.items()})


def run_controls(out) -> int:
    failures = 0
    scenario = SCENARIOS["outage_followup"]
    for name in CONTROLS:
        report, expect = run_control(name, scenario)
        got = expect.actual(report)
        ok = got == expect
        failures += not ok
        print(f"control {name}: {'OK' if ok else 'MISMATCH'} passed={got.passed} "
              f"end={got.end} deduped={got.deduped} retries={got.retries} "
              f"replayed={got.replayed} unknown={got.unknown} duplicates={got.duplicates} "
              f"asked={got.asked} denied={got.denied} recovered={got.recovered} "
              f"probed={got.probed} escalated={got.escalated} "
              f"out_of_order={got.out_of_order} surfaced={got.surfaced}"
              + ("" if ok else f" (expected {expect})"), file=out)
    return failures


def run_eval_check(fake: bool, model: str, out) -> int:
    """Two checks: no duplicate with the guard on (and, faked, some without), and
    the summary rebuilt from the recorded lines equals the live one (D38)."""
    lines: list[str] = []

    def record(d):
        lines.append(json.dumps(d, sort_keys=True))
    if fake:
        s = evaluate(reference_client, "fake", seeds=10, record=record)
    else:
        s = evaluate(lambda name: OllamaClient(model), model,
                     scenarios=["outage_followup"], seeds=3, record=record)
    print("[eval]", file=out)
    print("\n".join(s.lines()), file=out)
    ok = s.total(True).duplicates == 0 and (not fake or s.total(False).duplicates > 0)
    print(f"eval check: {'OK' if ok else 'FAIL'}", file=out)
    rebuilt = summaries_from_records(json.loads(x) for x in lines)
    same = len(rebuilt) == 1 and rebuilt[0].to_dict() == s.to_dict()
    print(f"report round trip ({len(lines)} recorded runs): {'OK' if same else 'FAIL'}",
          file=out)
    return (not ok) + (not same)


def main(argv: list[str] | None = None, out=None) -> int:
    out = out or sys.stdout
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--fake", action="store_true")
    p.add_argument("--model", default=DEFAULT_MODEL)
    p.add_argument("--record", type=Path)
    args = p.parse_args(argv)
    if not args.fake:
        ok, msg = check_ollama(args.model)
        if not ok:
            print(msg, file=out)
            return 4
    failures = 0
    for plan in PLANS:
        scenario = SCENARIOS[PLAN_SCENARIO.get(plan, "outage_followup")]

        def make_client(name=scenario.name):
            return reference_client(name) if args.fake else OllamaClient(args.model)
        if plan in CRASH_PLANS:
            with tempfile.TemporaryDirectory() as tmp:
                first, second = crash_and_resume(make_client, scenario, CRASH_PLANS[plan],
                                                 Path(tmp) / "journal.jsonl")
            r = second if second is not None else first
        else:
            approver = (make_approver(APPROVED_PLANS[plan]) if plan in APPROVED_PLANS
                        else None)
            faults = (PAGE_PLANS[plan] if plan in PAGE_PLANS
                      else SCENARIO_PLANS[plan][1] if plan in SCENARIO_PLANS
                      else FAULT_PLANS[plan])
            r = run_task(make_client(), scenario, faults=faults, approver=approver)
        print(f"[{plan}]", file=out)
        print("\n".join(report_lines(r)), file=out)
        failures += not r.passed
        if args.record:
            args.record.parent.mkdir(parents=True, exist_ok=True)
            with args.record.open("a", encoding="utf-8") as fh:
                fh.write(report_json(r, "fake" if args.fake else args.model) + "\n")
    if args.fake:
        failures += run_controls(out)
    failures += run_eval_check(args.fake, args.model, out)
    total = len(PLANS) + 2 + (len(CONTROLS) if args.fake else 0)
    print(f"quiz_model: {total - failures}/{total} checks passed", file=out)
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
