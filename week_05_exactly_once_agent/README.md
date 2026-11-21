# Week 05: Exactly Once Agent

An operations agent for a local model that runs an incident follow up on a simulated ops desk (create a ticket, comment, post a notice, set a status) while the network loses requests and replies. The question it answers: **did every write the agent meant to make happen exactly once?**

* Every write gets an idempotency key from the run id, the tool and its canonical arguments.
* The journal records the intent before the write is sent, then each attempt and the outcome (`done`, `failed`, `unknown`), optionally as a JSONL file.
* Timeouts are retried with the same key, so a retry after a lost reply is deduplicated by the service. The model repeating a write gets the journalled result instead of a second effect. An ambiguous write is never sent again.
* Sensitive writes (`send_notice`, `set_status`) can require an approval bound to that exact write: the token is the action key, it is used once, a changed argument is refused, a denial is not asked again, and a replayed approved write is answered from the journal without asking.
* A run can crash before any journal event (`--crash-at N`) and be resumed from its journal file (`--resume`). The resume reads every unsettled write back from the desk by key before anything is sent: applied ones are settled `done`, the rest are sent once, an approval already used is restored, and the model is told what is done.
* `page_oncall` goes to a pager with no idempotency keys (scenario `sev1_page`). The executor journals how many pages the team had before sending and, after a timeout, reads the pager back for the same message: found means it landed and is not resent, not found means one retry is safe. If the pager cannot be read (`--no-probe`) a timed out page is never retried: it is `unknown` and reported as `ESCALATE` for a human.
* The verdict comes from the service's own list of applied effects, never from the model or the journal. Scenarios can also require an order (`rollback_announce`: in_progress before resolved before the all clear), and a scenario with two new tickets (`team_handoff`) binds each id by team, so the comment and notice must name both.
* Every report also carries a rubric (`rubric N/4`): completion, exactly once, whether every `unknown` write is named as uncertain in the finish summary, and tool calls over the scripted reference (slack 2). Only the first two decide pass or fail.
* `--no-guard` runs the naive baseline (no keys, blind retries), which the controls show opening a second ticket and posting a second notice under the same faults.

See [PRD.md](PRD.md) for the plan, [flow.md](flow.md) for the diagram and [decision.md](decision.md) for why.

## Run it

Requires Python 3.10+ and, for live runs, [Ollama](https://ollama.com) with a tool calling model.

```bash
ollama pull qwen3:4b
cd week_05_exactly_once_agent
PYTHONPATH=src python3 -m exactly_once check                 # is Ollama up and the model pulled?
PYTHONPATH=src python3 -m exactly_once run                   # the model does the follow up
PYTHONPATH=src python3 -m exactly_once run --fault create_ticket:1:timeout_after --journal /tmp/j.jsonl
PYTHONPATH=src python3 -m exactly_once run --fault create_ticket:1:timeout_after --no-guard   # watch it duplicate
PYTHONPATH=src python3 -m exactly_once run --approver auto   # approvals before notice and status
PYTHONPATH=src python3 -m exactly_once run --crash-at 9 --journal /tmp/j.jsonl --desk /tmp/desk.json   # dies, exit 3
PYTHONPATH=src python3 -m exactly_once run --resume /tmp/j.jsonl --desk /tmp/desk.json                 # reconciles and continues
PYTHONPATH=src python3 -m exactly_once run --scenario sev1_page --fault page_oncall:1:timeout_after --no-probe   # escalates
PYTHONPATH=src python3 -m exactly_once run --scenario rollback_announce --fault set_status:2:timeout_after   # status chain
PYTHONPATH=src python3 -m exactly_once run --scenario team_handoff --fault create_ticket:2:timeout_after       # two tickets
PYTHONPATH=src python3 -m exactly_once eval --seeds 5 --markdown --record results/eval_qwen3_4b.jsonl   # seeded faults, guard on vs off
```

Without Ollama:

```bash
PYTHONPATH=src python3 -m exactly_once list                  # scenarios and controls
PYTHONPATH=src python3 -m exactly_once run --fake            # scripted reference
PYTHONPATH=src python3 -m exactly_once run --control lost_outcome
PYTHONPATH=src python3 -m exactly_once run --control unguarded_approved_replay   # per tool approval lets a replay through
PYTHONPATH=src python3 -m exactly_once run --control crash_after_send   # crash after the desk applied, resume reads it back
PYTHONPATH=src python3 -m exactly_once run --control page_lost_after_commit   # pager read back, one page
PYTHONPATH=src python3 -m exactly_once run --control unguarded_page_retry     # the on call is paged twice
PYTHONPATH=src python3 -m exactly_once run --control rollback_out_of_order    # every effect once, wrong order: FAIL
PYTHONPATH=src python3 -m exactly_once run --control lost_outcome_surfaced    # rubric 4/4: the summary admits the unknown
PYTHONPATH=src python3 -m exactly_once eval --fake --seeds 10   # every scenario, 10 seeded fault plans, guard on vs off
PYTHONPATH=src python3 -m exactly_once eval --fake --kind timeout_after --kind timeout_before --markdown
python3 -m pytest -q                                         # 170 tests, fake LLM
python3 quiz/quiz_model.py --fake                            # 36 checks
python3 quiz/quiz_model.py --record results/qwen3_4b.jsonl   # live quiz with the model
```

Fault spec: `tool:attempt:kind` with kind `timeout_before` (lost before it is applied), `timeout_after` (applied, reply lost) or `error` (503). Attempts count every call the service receives for that tool, retries included. Exit codes: 0 pass, 1 fail, 2 bad crash or resume flags, 3 crashed, 4 Ollama not ready.

`eval` runs every scenario (or `--scenario`, repeatable) on seeds 0 to N-1. Seed 0 has no faults; every other seed draws a fault plan from a generator seeded by the scenario name and the seed, so the same seed means the same faults anywhere. Each plan runs with the guard and with the naive baseline. It prints one row per scenario and guard plus ALL rows (pass rate, runs with a duplicate or a missing write, duplicated and missing effects, unknowns, escalations, mean rubric) as lines, `--json` or `--markdown`, and checks the invariant: no duplicated effect with the guard on. Options: `--rate` (default 0.25 per attempt), `--kind` (repeatable), `--no-probe`, `--min-pass-rate`, `--record` (one JSON report per run with its seed). Exit codes: 0 invariant holds and the guarded pass rate meets the floor, 1 not, 2 bad flags, 4 Ollama not ready.

Fake eval, 10 seeds, default rate and kinds: guard on 28/40 (70%) with 0 duplicated effects; guard off 20/40 (50%) with 9 runs and 10 effects duplicated. With timeouts only the guard passes 39/40 and the baseline 21/40 (29 duplicated effects); with 503s only both pass 18/40, because a refused write is a missing write, not a duplicate (D35).

## Status

Day 6 of 7: service, journal, guarded executor, approvals bound to one exact action, crash and resume with reconcile by key, a pager without keys (probe or escalate), four scenarios with order checks, a grading rubric, 27 controls, eval over seeded fault schedules (guard on vs off, lines, JSON or Markdown), CLI, quiz. Next: close out with results/run_baseline.sh for qwen3:4b, results table and retro (day 7).
