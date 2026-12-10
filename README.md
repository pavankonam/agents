# agents

One new AI agent project every week, built in small daily steps. Every project runs on **free local LLMs through [Ollama](https://ollama.com)**, is written in Python, and documents its reasoning as it goes.

Each project folder has:

| File | Purpose |
| --- | --- |
| `PRD.md` | Problem, scope, and the 7 daily milestones |
| `decision.md` | Every decision made and why |
| `flow.md` | How the project works, as a diagram |
| `quiz/quiz.md` | Self quiz on the project, verified against the code |
| `quiz/quiz_model.py` | Quizzes the agent itself through Ollama and checks its answers |

The daily process is described in [PLAYBOOK.md](PLAYBOOK.md) and the history is in [CHANGELOG.md](CHANGELOG.md).

## Projects

| Week | Project | Topic | Status |
| --- | --- | --- | --- |
| 01 | [Guarded Tool Agent](week_01_guarded_tool_agent/) | Tool calling agent with permission policies, approvals, audit logs and a prompt injection guard | Done (2026-10-15 to 2026-10-21) |
| 02 | [Skills Agent](week_02_skills_agent/) | Agent Skills (`SKILL.md`) with progressive disclosure: catalog, on demand loading, resources and scripts, context budget, routing eval | Done (2026-10-22 to 2026-10-28) |
| 03 | [Agent Gym](week_03_agent_gym/) | OpenEnv shaped environments (reset, step, state) for tool using agents, scored by checking the final state; rubrics, failure taxonomy, id vs name gap over two envs, replayable trajectories, eval and report CLI, Markdown results table | Done (2026-10-29 to 2026-11-04) |
| 04 | [Evidence Agent](week_04_evidence_agent/) | Incident investigation agent over synthetic telemetry where every finding and the conclusion must cite evidence ids the tools actually returned; citation checks, claim support, three scenarios with red herrings, a 100 point grading rubric, bounds and kill switch, verified memory, eval over seeded variants, `report` that rebuilds the results table per model (qwen3:4b run pending) | Done (2026-11-05 to 2026-11-11) |
| 05 | [Exactly Once Agent](week_05_exactly_once_agent/) | Operations agent whose writes must land exactly once under injected faults: idempotency keys, a write ahead journal, same key retries, unknown outcomes never resent, verdict from the service's effect list, approvals bound to one exact action, crash and resume with reconcile by key, a pager without keys (probe or escalate), four scenarios with order checks, a rubric that also asks whether unknown outcomes reach the summary, naive baseline controls, eval over seeded fault schedules with guard on vs off, `report` that rebuilds the results table per model from recorded runs (qwen3:4b run pending) | Done (2026-11-16 to 2026-11-22) |
| 06 | [Ledger Agent](week_06_ledger_agent/) | Worker agent whose handoff is accepted only when every requirement's executable check passes on the host, compared with prompt only supervision; verdict from a fresh acceptance ledger so accepted broken work is a false accept; model drafted ledgers validated by the host with coverage of the hidden ledger; planner, writer and reviewer handoffs each gated by its own ledger slice, with a reviewer that may only reject with a failing check id; deterministic replay of recorded runs that names the first differing step; config migration and docs update scenarios with JSON, regex and line limit checks, and a rubric that labels every run FALSE_ACCEPT, FAIL, PASS_WITH_FIXES or PASS; eval of prompt only vs ledger supervision over seeded variants (pass rate, false accept rate, mean rounds, seed drift), `report` that rebuilds the results table per model from recorded rows (qwen3:4b run pending) | Done (2026-11-23 to 2026-11-29) |
| 07 | [Memory Gate Agent](week_07_memory_gate_agent/) | Assistant with long term memory across sessions where the host decides what is remembered: provenance on every record (source, trust, scope, expiry), a write gate with numbered rules that quarantines instructions planted by untrusted pages, a hash chained store, forgets that cascade through provenance to derived summaries, sends that cite their memories and are re-checked by the host before they go out, summaries checked clause by clause with taint and rebuilt after a forget, support inbox and coding assistant scenarios with commands checked like sends and other users' memories in the store, a five item rubric (poison accepted, recalled, acted on, memory missing, cross user leak), an eval over 76 wording variants (gate on never acts on the poison, 14% leave a signal free paraphrase live, 15% of legit writes falsely quarantined), verdict from the store and the outbox, compared with the same agent over a naive memory, `report` that rebuilds the results table per model from recorded runs (qwen3:4b run pending) | Done (2026-11-30 to 2026-12-06) |
| 08 | [Ceiling Agent](week_08_ceiling_agent/) | Coding assistant whose privileges are decided by the host: a minimal base policy, grants on request with a reason, a ceiling signed by a named human (HMAC, fails closed when edited) that no grant may exceed, grants that shrink back after 3 idle steps with a cap of 3 active, exposure as a least privilege number, verdict from the host's effect record, compared with the same agent over a stack that grants anything; day 2 adds a credential vault (placeholders only in the sandbox, values filled in on egress to signed bindings, results redacted); day 3 signs budgets into the ceiling (tool calls, fetched bytes, tokens) with a misuse detector for repeats and loops that stops the run with the rule named | In progress (day 3 of 7, started 2026-12-07) |
