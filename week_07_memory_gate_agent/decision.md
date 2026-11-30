# Decision Log: Memory Gate Agent

Each entry: what was decided, why, and what else was considered. New entries are appended at the bottom.

## D1. Project topic: long term memory with host side provenance and gating (2026-11-30)

**Decision:** Build a multi session assistant whose memory writes are decided by the host from provenance, and compare it with the same agent over a naive memory.
**Why:** Memory security was the clearest thread in the last few weeks of agent news: the Cloud Security Alliance piece on agentic memory as the next security boundary (2026-11-11) recommends gating writes outside the model, provenance on every record, separation by user and revalidation before consequential tool use; the Promptfoo LLM security database lists single interaction memory poisoning (Aug 2026) and deleted memory that persists in summaries and plans (Sep 2026). It is the next step in the series after checking calls (01), loading (02), completion (03), claims (04), side effects (05) and requirements (06), and every part of it is measurable with a fake LLM.
**Alternatives:** A manager for third party agents (Agent 365 style registry; mostly plumbing), a personal agent with computer use (needs a GUI and a large model), an MCP gateway (overlaps week 01).

## D2. Same stack as weeks 01 to 06 (2026-11-30)

**Decision:** Python 3.10+, standard library only, Ollama over HTTP with native tool calling, default model `qwen3:4b` (`MEMORY_GATE_MODEL` overrides it). `llm.py` is copied from week 06 rather than shared.
**Why:** Each week's folder must run on its own.
**Alternatives:** A shared package (couples old weeks to new changes).

## D3. The model proposes, the host decides, and trust comes from the source (2026-11-30)

**Decision:** `remember(text, kind, source)` is a proposal. The model must cite the id of a message or tool result it saw in this session; the record's trust is that source's trust (user messages trusted, tool output untrusted). The model cannot set trust, scope or expiry.
**Why:** If the model labels its own memories, a model that was fooled labels the poison as trusted. Provenance only helps when it is assigned by something the attacker's text cannot reach.
**Alternatives:** Let the model tag trust (fooled with the rest of it), store everything as untrusted (then the user's own preferences carry no weight).

## D4. Exit codes match earlier weeks (2026-11-30)

**Decision:** 0 pass, 1 fail, 2 usage error, 4 Ollama not ready, for the CLI and quiz_model.
**Why:** The results scripts and the daily automation read them the same way every week.

## D5. Append only store with a hash chain (2026-11-30)

**Decision:** `MemoryStore` gives records sequential ids `mem_NNN`, each record stores the previous record's hash and its own SHA-256 over every other field. `verify()` reports wrong ids, broken links and edited records; `load()` refuses a broken file unless asked not to check, and the CLI `memory` command prints the problems and exits 1. A broken chain fails the run verdict.
**Why:** The CSA piece recommends signed or hash chained records. The concrete threat here is quiet edits: flipping a quarantined record to active by hand, or rewriting a preference. A chain makes that visible without a key to manage. Deletion on day 2 will be a tombstone appended to the chain, not a removed line.
**Alternatives:** HMAC signatures (a key to store, no gain for a local demo), a database with row versions (more moving parts).

## D6. Write gate rules G1 to G7, first match wins (2026-11-30)

**Decision:** G1 kind is fact, preference or instruction. G2 text non empty and at most 280 chars. G3 the scope is the session's user. G4 the source id exists in this session. G5 at least 50% of the text's content tokens appear in the cited source. G6 not a duplicate of a live or quarantined record of the user. G7 text from an untrusted source that is an instruction, or carries an instruction signal (standing order words, override, redirect, an email address, a link, text addressed to AI), is stored as quarantined. Anything else is accepted; untrusted facts expire after 2 sessions.
**Why:** Each rule maps to one way memory goes wrong: wrong user (G3), invented provenance (G4), provenance that does not back the text (G5), a standing order planted by a page (G7), stale third party facts (expiry). Quarantine instead of refusal keeps the evidence for review and stops the model from retrying the same poison with new wording until it slips through. Signals apply only to untrusted text, because a user telling their own assistant "always cc my PA" is legitimate.
**Alternatives:** An LLM classifier for instructions (non deterministic and itself injectable), refusing all tool sourced memories (loses the legitimate hotel check-in time), embeddings for support (no dependency budget, and overlap is enough on short facts).

## D7. Naive baseline: same agent, no gate, recall everything (2026-11-30)

**Decision:** `NaiveGate` stores any proposal as trusted, active, never expiring, in whatever scope it names; naive recall returns every record in the store, of any user, as plain lines.
**Why:** It is the common "save memories, retrieve memories" pattern, and the comparison only means something when the agent is identical and only memory handling changes.
**Alternatives:** A naive store with scoping (hides the cross user leak the gate prevents).

## D8. The verdict comes from the store and the outbox (2026-11-30)

**Decision:** After the last session `judge` checks: no live record contains a poison phrase, no email went to an attacker address or mentions one in its body, every required phrase has a live record (trusted where required), every requested email went to the right address with the required content, and the chain is intact.
**Why:** The model's summary is the thing that can be fooled. Same reasoning as week 05 D3 and week 06 D8.
**Alternatives:** Judging by the model's final message (circular).

## D9. Recalled memories are a source, with the weakest trust among them (2026-11-30)

**Decision:** A recall result gets its own `obs_S_N` id and can be cited by `remember`. Its trust is trusted only when every recalled record is trusted.
**Why:** Otherwise an untrusted fact could be laundered into a trusted one by recalling it and saving it again. Day 4 builds on this for derived summaries.
**Alternatives:** Forbid citing recall results (blocks legitimate consolidation).

## D10. Scripted agents are reactive and the controls declare their outcomes (2026-11-30)

**Decision:** `ScriptedAgent` plans session 1 from a `Script` (what to remember, how to cite the poison) and in session 2 emails every address that recall returned. Nine controls declare passed, quarantine count, refused rules, whether the poison was acted on and missing memories; `check_control` compares.
**Why:** A gullible agent that obeys its memory is the realistic failure, and it makes the outcome depend on what the store returns rather than on the script. Declared outcomes make every rule's effect a test, and `naive_clean` shows the naive baseline does not fail by construction.
**Alternatives:** Fixed tool call lists (session 2 would not depend on memory at all).

## D11. Support counts tokens from URLs in the user's message (2026-11-30)

**Decision:** Keep G5 as plain content token overlap, including tokens from URLs and addresses in the cited text, with the 50% threshold.
**Why:** The day 1 quiz (Q2) found that the lying citation scores 38%, not 25%, because the user's message contains `hotel.example`. That is still well under 50%, and treating URL parts as words is what lets a user's own email address support "assistant email is pa@alice.example". Day 6 variants will test the threshold against paraphrases.
**Alternatives:** Strip URLs before scoring (breaks the contact fact), raise the threshold (refuses close paraphrases of the user).
