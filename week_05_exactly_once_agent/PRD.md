# PRD: Exactly Once Agent

**Week:** 05 (2026-11-16 to 2026-11-22)
**Stack:** Python 3.10+, Ollama (local, free), standard library only

## 1. Why this project

The research pass on 2026-11-16 (news of 2026-11-09 to 2026-11-16) kept circling one failure: an agent that **does** things can do them **twice**.

* A developer report (2026-11-16) says approved MCP write actions in OpenAI's Responses API can execute twice when a response continues with a hosted read, which breaks idempotency in agent workflows.
* AT&T (2026-11-15) runs nearly 500 autonomous workflows in production and keeps humans in the loop until accuracy is in the mid to high 90s; digna (2026-11-15) stresses logging and checking answers against source records.
* Automattic's Spacefast (2026-11-10) lets agents publish apps with rollbacks and approval checks for sensitive actions; AWS AgentCore (2026-11-12) adds gateway fallback and Step Functions as callable tools, where retries are routine.
* The practitioner writing around it (idempotent operations for agents, MCP tool idempotency for safe retry, "your agent can ask permission and still run twice") converges on the same fixes: idempotency keys, a write ahead journal, and never blindly retrying an ambiguous write.

This project builds a small operations agent for a local model that does a multi step follow up on a simulated ops desk (create a ticket, comment, post a notice, set a status) while the network injects faults. **Every intended write must take effect exactly once**, checked by code from the service's own effect list. Week 01 controlled which tools an agent may call, week 02 what it loads, week 03 whether it finished the job, week 04 whether what it says is backed by what it saw; week 05 asks whether what it **did** happened **once**.

Sources: [AI agent news, week of 2026-11-16](https://aiagentstore.ai/ai-agent-news/this-week), [How to design idempotent operations for AI agents](https://www.fast.io/resources/ai-agent-idempotent-operations/), [MCP tool idempotency for safe retry](https://dev.to/jeff_pdc/mcp-tool-idempotency-for-safe-retry-blp).

## 2. Goals

1. A simulated ops desk with idempotency keys and injectable faults (lost before commit, lost after commit, refused), whose effect list is the ground truth.
2. A journal that records each intended write before it is sent, and an executor that retries timeouts with the same key and never resends an ambiguous write.
3. Approvals bound to one exact action, consumed once, so an approved write cannot run twice or with changed arguments.
4. Crash and resume from the journal file, reconciling unsettled writes before anything is sent again.
5. Writes to services without keys: probe by reading back, or stay at most once and escalate.
6. An eval over seeded fault schedules that compares the guard against the naive baseline.

## 3. Non goals

* No real ticketing, chat or pager service. The desk is in process.
* No distributed transactions or two phase commit across services.
* No cloud or paid LLM APIs.

## 4. Users

An engineer who wants a local model to run follow up chores after an incident and needs to know that a flaky network will not open two tickets or page someone twice.

## 5. Daily milestones

* [x] **Day 1 (Mon 11/16):** Research, PRD, decision log, flow, quiz. `OpsDesk` service (tickets, comments, notices, statuses; idempotency key store; faults per tool attempt: `timeout_before`, `timeout_after`, `error`), `ActionJournal` (intent before send, attempt, done, failed, unknown; JSONL file and `load`), guarded `Executor` (key from run id, tool and canonical arguments; same key retries; repeated write answered from the journal; unknown never resent) and the naive unguarded baseline, `outage_followup` scenario with four expected effects chained by the new ticket id, verdict from the effect list (missing, duplicate, unexpected), agent loop, CLI (`list`, `check`, `run --fake --control --fault --no-guard --journal --json --record`), scripted reference and 8 controls with declared outcomes, quiz_model (3 fault plans live, plus controls in `--fake`), 48 tests.
* [x] **Day 2 (Tue 11/17):** Approvals bound to the action: sensitive writes need an approval whose token is the action key; a token is consumed once, a write whose arguments changed after approval is refused, and a continuation that replays an already approved call (the Responses API report) is answered from the journal. Approver is a policy object (auto, deny, scripted) so tests stay deterministic. Done: `approval.py` (`ApprovalGate`, auto, deny and scripted approvers, naive per tool gate for the baseline), journal checked before the gate, one approval covers its retries, a denial is not asked again, approvals in reports and JSON, `run --approver`, 3 new controls, a fourth quiz_model plan, 63 tests.
* [x] **Day 3 (Wed 11/18):** Crash and resume: crash injection after any journal event, `run --resume JOURNAL` rebuilds the journal, reconciles `intent` and `unknown` actions by reading the desk back before resending, and tells the model what is already done. Invariant test over every crash point: each expected effect exactly once. Done: crash before any journal event (`crash_at`, exit 3), `OpsDesk.lookup` by key and desk save/load, `Executor.reconcile` (found: done, not found: failed and may be sent once), approvals restored from the `approved` intent flag, resume note to the model, `run --crash-at N --resume JOURNAL --desk PATH`, 4 crash controls, a fifth quiz_model plan, invariant test over every crash point under four fault plans with and without approvals, 99 tests.
* [x] **Day 4 (Thu 11/19):** Writes without keys: a `page_oncall` tool on a pager with no idempotency support; the executor probes by reading recent pages before a retry, and with no probe it stays at most once and reports an escalation instead of guessing. Done: `page_oncall` (keys ignored by the pager) and `list_pages` (a read, refused when the pager has no history API), page marker journalled with the intent, probe after every timeout (found: done, not found: one more attempt, all lost: failed), no probe: `unknown`, escalated, never retried, reconcile after a crash probes from the marker or escalates, `sev1_page` scenario, `run --no-probe`, 6 pager controls, a sixth quiz_model plan, invariants over every crash point (with a probe: exactly once; without: at most once, and anything missing is escalated), 124 tests.
* [x] **Day 5 (Fri 11/20):** Two more scenarios (a rollback announcement with a status chain, a multi team handoff with two tickets) and a grading rubric: completion, exactly once, unknown outcomes surfaced in the finish summary, steps over the reference. Done: `rollback_announce` (six writes, order pairs in_progress before resolved before the all clear, `out_of_order` in the effect check) and `team_handoff` (two new tickets bound to `$new` and `$second` by team, comment and notice must name both), `rubric.py` (`Grade`: completion, exactly once, unknowns surfaced, steps within +2 of `reference_steps`, score out of 4; the verdict is unchanged), rubric line and JSON `grade` on every report, 6 new controls and `surfaced` declared on the old unknown controls, two quiz_model plans (35 checks), invariants under seven fault plans and every crash point for both scenarios, 158 tests.
* [x] **Day 6 (Sat 11/21):** Eval over seeded fault schedules: N seeds per scenario, guard on vs off, pass rate, duplicate and missing effect rates, unknowns; lines, JSON or Markdown; fixed exit codes. Done: `evaluation.py` (`fault_schedule`: seed 0 clean, otherwise each reachable attempt number of each write tool faulted with probability `rate`, kind drawn from `kinds`, generator seeded by `scenario|seed`; `evaluate` runs guard on and off per seed on a fresh desk; `Row` and `Summary` with pass rate, runs with a duplicate or missing write, duplicated and missing effect counts, unknowns, escalations, mean rubric; lines, JSON, Markdown; invariant check), CLI `eval` (`--scenario`, `--seeds`, `--rate`, `--kind`, `--no-probe`, `--min-pass-rate`, `--json`, `--markdown`, `--record`, exit 0/1/2/4), quiz_model eval check (36), 170 tests including the invariant over 30 seeds per scenario at rate 0.35.
* [x] **Day 7 (Sun 11/22):** Close out: `results/run_baseline.sh` for qwen3:4b, README results table, retro in decision.md, project closed in state.json. Done: `Row.add_record` as the one counting path, records carry rate, kinds and probe flag, `summaries_from_records` (one summary per model, last record per run key wins), CLI `report FILE... [--json|--markdown]` (exit 0/1/2), `results/run_baseline.sh`, committed `results/fake_eval.jsonl` (80 runs) and `results/RESULTS.md`, quiz_model report round trip (37 checks), retro, 176 tests. The live qwen3:4b run is one command on the Mac and still pending.

## 6. Success criteria

* `python3 -m pytest -q` passes with the fake LLM, no Ollama needed.
* `python3 quiz/quiz_model.py --fake` passes: the reference passes on every fault plan with each effect once, and every control ends exactly as declared, including the unguarded controls failing with a duplicate.
* With the guard on, no fault plan in the tests or the eval ever produces a duplicated effect (checked every day).
* A real qwen3:4b run recorded in `results/` before day 7 (carried over from the week 03 and week 04 retros).
