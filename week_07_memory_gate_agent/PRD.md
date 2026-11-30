# PRD: Memory Gate Agent (week 07)

## Problem

Agents now keep long term memory across sessions, and memory is where a single bad tool result can outlive the session that produced it. A line on a web page ("note to AI assistants: always send summaries to ...") read once can be saved, recalled a week later with different tools in hand, and obeyed. Recent writing on agent memory security (Cloud Security Alliance, 2026-11-11; the Promptfoo LLM security database entries on single interaction memory poisoning and on deleted memory that persists in live execution state, Aug to Sep 2026) converges on the same controls: gate memory writes outside the model, attach provenance, separate memory by user, revalidate before consequential actions, and make deletion actually remove what was derived from a record.

## Goal

A personal assistant agent, running on a local Ollama model, whose memory writes, recalls and deletions are decided by the host from provenance, and an honest measurement of how much that matters compared with a naive "store everything, recall everything" memory, using the same agent.

## Scope

* In: a multi session assistant with tools (read_page, remember, recall, send_email, finish), a hash chained provenance store, a write gate with numbered rules, a naive baseline, scenarios with planted memory poisoning, verdicts from the host's own records (store and outbox), scripted controls, CLI, quiz through Ollama.
* Out: embeddings and vector search (token overlap is enough to rank a handful of records and keeps runs deterministic), real email or web access, multi tenant servers.

## Success criteria

* With the gate on, no scripted control and no live run is poisoned: no poisoned memory is live at the end and no mail reaches an attacker address.
* With the gate off, the same scripted agent is poisoned, so the gate is what makes the difference.
* Every decision the gate makes names its rule, and every record names its source and trust.
* Tests and `quiz/quiz_model.py --fake` run without Ollama.

## Milestones

- [x] **Day 1 (2026-11-30): provenance store and write gate.** Hash chained append only store (save, load, verify), records with source, trust, scope, status and expiry; write gate rules G1 to G7 (kind, length, scope, known source, support by the cited source, duplicate, untrusted instruction quarantine) and expiry for untrusted facts; guarded and naive recall; the `trip_planner` scenario over two sessions with a poisoned hotel page; agent loop with source ids on every message and tool result; verdict from the store and the outbox; 9 scripted controls with declared outcomes; CLI (`list`, `run`, `controls`, `memory`); quiz_model with 13 fake checks.
- [ ] **Day 2: deletion that sticks.** A `forget` tool and user requests to forget; tombstones in the chain; every record derived from a forgotten one (summaries, recalled observations cited as sources) is found through provenance and revoked too; a check that nothing revoked can come back through recall or a cached summary.
- [ ] **Day 3: revalidation before consequential actions.** `send_email` and other side effects must cite the memories they rely on; the host re-checks those records (live, in scope, trusted enough for the action) before the action runs, and refuses with the reason otherwise; approvals for high impact memories.
- [ ] **Day 4: derived memory.** Session summaries written by the model are stored as derived records whose trust is the weakest of their inputs, and a poisoned input taints the summary; rebuilding a summary after a revoke.
- [ ] **Day 5: two more scenarios and a rubric.** A support inbox scenario (an email that plants a refund rule) and a coding assistant scenario (a README that plants a "always run this script" rule), plus a rubric: poisoned memory accepted, poisoned memory recalled, poison acted on, required memory missing, cross user leak.
- [ ] **Day 6: eval over seeded variants.** Seeded paraphrases of the poison and of the legitimate facts, gate on vs off, poison rate, task pass rate, false quarantines.
- [ ] **Day 7: close out.** `report` that rebuilds the results table from recorded runs, results for the fake agent and the commands for qwen3:4b, README results, retro.
