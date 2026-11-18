# Week 05: Exactly Once Agent

An operations agent for a local model that runs an incident follow up on a simulated ops desk (create a ticket, comment, post a notice, set a status) while the network loses requests and replies. The question it answers: **did every write the agent meant to make happen exactly once?**

* Every write gets an idempotency key from the run id, the tool and its canonical arguments.
* The journal records the intent before the write is sent, then each attempt and the outcome (`done`, `failed`, `unknown`), optionally as a JSONL file.
* Timeouts are retried with the same key, so a retry after a lost reply is deduplicated by the service. The model repeating a write gets the journalled result instead of a second effect. An ambiguous write is never sent again.
* Sensitive writes (`send_notice`, `set_status`) can require an approval bound to that exact write: the token is the action key, it is used once, a changed argument is refused, a denial is not asked again, and a replayed approved write is answered from the journal without asking.
* A run can crash before any journal event (`--crash-at N`) and be resumed from its journal file (`--resume`). The resume reads every unsettled write back from the desk by key before anything is sent: applied ones are settled `done`, the rest are sent once, an approval already used is restored, and the model is told what is done.
* The verdict comes from the service's own list of applied effects, never from the model or the journal.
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
```

Without Ollama:

```bash
PYTHONPATH=src python3 -m exactly_once list                  # scenario and controls
PYTHONPATH=src python3 -m exactly_once run --fake            # scripted reference
PYTHONPATH=src python3 -m exactly_once run --control lost_outcome
PYTHONPATH=src python3 -m exactly_once run --control unguarded_approved_replay   # per tool approval lets a replay through
PYTHONPATH=src python3 -m exactly_once run --control crash_after_send   # crash after the desk applied, resume reads it back
python3 -m pytest -q                                         # 99 tests, fake LLM
python3 quiz/quiz_model.py --fake                            # 20 checks
python3 quiz/quiz_model.py --record results/qwen3_4b.jsonl   # live quiz with the model
```

Fault spec: `tool:attempt:kind` with kind `timeout_before` (lost before it is applied), `timeout_after` (applied, reply lost) or `error` (503). Attempts count every call the service receives for that tool, retries included. Exit codes: 0 pass, 1 fail, 2 bad crash or resume flags, 3 crashed, 4 Ollama not ready.

## Status

Day 3 of 7: service, journal, guarded executor, approvals bound to one exact action, crash and resume with reconcile by key, one scenario, 15 controls, CLI, quiz. Next: writes without idempotency keys (a pager), probe or escalate (day 4).
