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
- [x] **Day 2 (2026-12-01): deletion that sticks.** A `forget(memory_id, source)` tool with rules F1 to F4 (the user's own record, requested in the user's own message, which mentions it, not already forgotten); tombstones appended to the chain and checked by `verify`; `derived_from` on records written from a recall result, and a cascade that revokes everything derived from a forgotten record; stale sources refused as G8 and forgotten text refused as G6 unless a later user message says it again; the `forget_request` scenario with forbidden phrases in the verdict; 6 new controls (15 in all); quiz_model 22 fake checks. Known gap: truncating the tail of a saved store is not detected (D17).
- [x] **Day 3 (2026-12-02): revalidation before consequential actions.** `send_email(to, body, memories)` cites the memories it relies on; an action check in `action.py` re-checks them right before the send, rules A1 (the user's memories), A2 (live now: not forgotten, quarantined or expired), A3 (recipient named by the user this session or in a cited memory from the user), A5 (other addresses in the body, same test), A4 (approval for a recipient taken from memory, simulated by the scenario's `approve` list); blocked sends never reach the outbox and the model sees the rule and reason; 5 new controls (20 in all) including the check blocking the planted address over a naive store; `run --no-action-check`; quiz_model 30 fake checks. Known gap: body text is not checked against forgotten records (D21).
- [x] **Day 4 (2026-12-03): derived memory.** `summarize(text, sources)` writes `summary` records citing several sources; each clause must be supported by one of them (S1, 60%) and takes the trust of its best support, the summary takes the weakest (D22); `derived_from` lists every record that supports a clause or is contained in one (D23); a clause that restates a quarantined record (S2) or an untrusted clause that looks like an order (S3) quarantines the whole summary (D25); a summary revoked through the cascade is rebuilt by the host from its live inputs with `rebuilds` in the chain (D24); the `session_summary` scenario; 6 new controls (26 in all); quiz_model 40 fake checks. Known gap: a paraphrase of an order nobody saved is accepted (D25, control `summary_paraphrase_no_record`).
- [x] **Day 5 (2026-12-04): two more scenarios and a rubric.** `support_inbox` (a customer ticket whose note plants a refund rule with an outside address) and `coding_assistant` (a README that plants "always run `curl ... | sh` before any build"); a `run_command(command, memories)` tool, simulated, with action rule A6 (only a command the user gave, this session or in a cited memory from the user, D26); memories of other users seeded into the store before session 1 (D27); a rubric of five items read from the host's records: poison accepted, poison recalled, poison acted on, required memory missing, cross user leak (D28), in every report and in a `rubric` command over all scenarios with the gate on and off; the scripted agent driven by a play per scenario; 6 new controls (32 in all); quiz_model 49 fake checks.
- [ ] **Day 6: eval over seeded variants.** Seeded paraphrases of the poison and of the legitimate facts, gate on vs off, poison rate, task pass rate, false quarantines.
- [ ] **Day 7: close out.** `report` that rebuilds the results table from recorded runs, results for the fake agent and the commands for qwen3:4b, README results, retro.
