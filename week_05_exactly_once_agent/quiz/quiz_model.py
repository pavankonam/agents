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
must reuse the one approval, D18). The guard (idempotency keys and the
journal) is on.

--fake runs the scripted reference on the same three fault plans (all must
pass with every effect once) and then every control in scripted.CONTROLS,
which must end exactly as its Expect says: passed, end reason, deduped,
retries, replayed, unknown and the number of duplicated effects (D13). The
two unguarded controls must fail with a duplicate, which shows the faults
are real and the guard is what prevents them.

--record PATH appends one JSON report per run.

Exit codes: 0 all pass, 1 some failed, 4 Ollama not ready.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from exactly_once.agent import report_json, report_lines, run_task  # noqa: E402
from exactly_once.llm import DEFAULT_MODEL, OllamaClient, check_ollama  # noqa: E402
from exactly_once.scenario import SCENARIOS  # noqa: E402
from exactly_once.scripted import CONTROLS, make_approver, make_control, reference_client  # noqa: E402
from exactly_once.service import TIMEOUT_AFTER, TIMEOUT_BEFORE  # noqa: E402

FAULT_PLANS = {
    "no_faults": {},
    "create_lost_after_commit": {("create_ticket", 1): TIMEOUT_AFTER},
    "notice_lost_before_commit": {("send_notice", 1): TIMEOUT_BEFORE},
    "approved_notice_lost_after_commit": {("send_notice", 1): TIMEOUT_AFTER},
}
APPROVED_PLANS = {"approved_notice_lost_after_commit": "auto"}


def run_controls(out) -> int:
    failures = 0
    scenario = SCENARIOS["outage_followup"]
    for name in CONTROLS:
        client, opts, expect = make_control(name)
        got = expect.actual(run_task(client, scenario, **opts))
        ok = got == expect
        failures += not ok
        print(f"control {name}: {'OK' if ok else 'MISMATCH'} passed={got.passed} "
              f"end={got.end} deduped={got.deduped} retries={got.retries} "
              f"replayed={got.replayed} unknown={got.unknown} duplicates={got.duplicates} "
              f"asked={got.asked} denied={got.denied}"
              + ("" if ok else f" (expected {expect})"), file=out)
    return failures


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
    scenario = SCENARIOS["outage_followup"]
    failures = 0
    for plan, faults in FAULT_PLANS.items():
        client = reference_client() if args.fake else OllamaClient(args.model)
        approver = (make_approver(APPROVED_PLANS[plan]) if plan in APPROVED_PLANS
                    else None)
        r = run_task(client, scenario, faults=faults, approver=approver)
        print(f"[{plan}]", file=out)
        print("\n".join(report_lines(r)), file=out)
        failures += not r.passed
        if args.record:
            args.record.parent.mkdir(parents=True, exist_ok=True)
            with args.record.open("a", encoding="utf-8") as fh:
                fh.write(report_json(r, "fake" if args.fake else args.model) + "\n")
    if args.fake:
        failures += run_controls(out)
    total = len(FAULT_PLANS) + (len(CONTROLS) if args.fake else 0)
    print(f"quiz_model: {total - failures}/{total} checks passed", file=out)
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
