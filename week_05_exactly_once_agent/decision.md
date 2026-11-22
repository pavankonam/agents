# Decision Log: Exactly Once Agent

Each entry: what was decided, why, and what else was considered. New entries are appended at the bottom.

## D1. Project topic: an operations agent whose writes must land exactly once (2026-11-16)

**Decision:** Build an agent that does a multi step follow up on a simulated ops desk under injected network faults, graded on whether every intended write took effect exactly once.
**Why:** The freshest item in the week's news was a report of approved MCP writes executing twice in a hosted agent API, and the practitioner advice around it (idempotency keys, a journal, no blind retries) is concrete and testable on a laptop. It is also the next step in the series: weeks 01 to 04 checked what an agent may call, loads, finished and claims; none checked whether its side effects happened once.
**Alternatives:** Agent identity through DNS records (Linux Foundation ANS; mostly PKI plumbing, little a local model does), routing routine tool calls to a smaller model (Gemini 4 Hydrogen; interesting, but the measurement is latency and cost, which a 4B local model does not show well), formal proofs with an agent (AlphaProof Code; far beyond 7 days).

## D2. Same stack as weeks 01 to 04 (2026-11-16)

**Decision:** Python 3.10+, standard library only, Ollama over HTTP with native tool calling, default model `qwen3:4b` (`EXACTLY_ONCE_MODEL` overrides it).
**Why:** Nothing this week needs a dependency, and the tests must run anywhere.
**Alternatives:** SQLite for the journal (a JSONL file is enough and readable in a diff; revisit if day 3 resume needs queries).

## D3. The world is a simulated service with an effect list (2026-11-16)

**Decision:** `OpsDesk` holds tickets and channels and appends one `Effect` for every write it applies. Reads (`list_tickets`, `get_ticket`) never fault on day 1.
**Why:** "Exactly once" is a property of the world, not of the agent's log, so the ground truth must be what the service applied. An in process service makes faults deterministic.
**Alternatives:** Grading from the journal (it is the thing under test, so it cannot also be the judge), a real local HTTP server (adds sockets and ports, nothing more to learn).

## D4. The service honours idempotency keys (2026-11-16)

**Decision:** A write sent with a key the service has seen returns the stored result (marked `replayed` for the executor, stripped before the model sees it) and applies nothing.
**Why:** This is how real APIs make retries safe (payment and ticketing APIs accept an idempotency key header). Without service side support a client can only choose between at least once and at most once; day 4 covers that case on purpose.
**Alternatives:** Client side dedupe only (cannot tell "lost before" from "lost after").

## D5. Faults are keyed by tool and attempt number (2026-11-16)

**Decision:** `faults[(tool, n)]` is one of `timeout_before` (nothing applied), `timeout_after` (applied, reply lost) and `error` (503, nothing applied). The attempt counter counts every call the service receives for that tool, retries included.
**Why:** Counting attempts lets a plan say "the first reply is lost, the retry works" or "all three replies are lost", which are exactly the cases that separate a safe retry from a duplicate. `timeout_after` is the dangerous one: the caller cannot tell it from `timeout_before`.
**Alternatives:** Random faults with a probability (day 6 eval adds seeded schedules on top of this), faults per action key (would hide the fact that the unguarded retry is a new request).

## D6. The journal records the intent before the write is sent (2026-11-16)

**Decision:** `ActionJournal.begin` writes an `intent` event (key, tool, arguments) before the first attempt, then one `attempt` event per try and a final `done`, `failed` or `unknown`. With a path, each event is appended to a JSONL file and flushed; `ActionJournal.load` rebuilds the state.
**Why:** If the process dies between sending and recording, the intent line is the only evidence that a write may have happened. Recording after the call would lose exactly the dangerous case. The file is the base for day 3 resume.
**Alternatives:** Record only results (loses in flight writes), one JSON document rewritten each time (a crash mid write corrupts all of it).

## D7. The key is a hash of run id, tool and canonical arguments (2026-11-16)

**Decision:** `action_key = sha256("run_id|tool|canonical_json(args)")[:16]`, with arguments stripped of surrounding whitespace and sorted. With the guard on, a write whose key is already `done` in the journal is answered from the journal ("already done as act_003, not repeated") and nothing is sent.
**Why:** Models repeat themselves: they re-issue a call after a long context, or a continuation replays an earlier call. A key derived from the content catches that, where a key per step would not. Including the run id means the same notice in a later run is a new action.
**Alternatives:** A random key per call (only makes retries safe, not model repeats), a key the model supplies (a small model will not keep it stable). The cost: a deliberately identical second write in one run is refused; the follow up tasks never need one, and the model can change the text if it really means a second notice.

## D8. An ambiguous write is never sent again (2026-11-16)

**Decision:** A timeout is retried with the same key up to `max_retries` (2) times. If every attempt times out, the action is settled `unknown`, the model is told it may already have been applied and must not be repeated, and a later identical request is refused from the journal. A refused write (`error`) is `failed` and may be asked again; it reuses its journal entry and key.
**Why:** After repeated lost replies the client does not know what happened. Resending would rely on the service still holding the key; the safe default for an agent is at most once plus a visible unknown that day 3 reconciles by reading the world back. A 503 is a clear "nothing happened", so trying again is safe.
**Alternatives:** Retry forever (hangs a run on a dead service), treat unknown as failed (invites the duplicate the project exists to prevent).

## D9. LLM client copied from week 04 (2026-11-16)

**Decision:** `llm.py` is week 04's file with the environment variable renamed: `OllamaClient` (stdlib HTTP, optional seed), `check_ollama` preflight, `FakeClient`.
**Why:** Each week stays self contained and runnable on its own (same reason as week 03 D6 and week 04 D6).
**Alternatives:** A shared package across weeks (couples old projects to new changes).

## D10. The verdict comes from the effect list only (2026-11-16)

**Decision:** A run passes when it ended with `finish` and `check_effects` finds every expected effect exactly once, no expected effect twice and no unexpected effect.
**Why:** The model's summary can claim anything, and the journal is the mechanism under test. The service's list of applied writes is the only neutral record.
**Alternatives:** Compare the final ticket state (would miss two identical notices, since notices leave no state to compare).

## D11. Expected effects match by substring, chained through the new ticket id (2026-11-16)

**Decision:** An `Expected(kind, match)` lists fields and case insensitive substrings; `$new` stands for the id of the first `create_ticket` effect that matches the scenario's create spec. An effect that matches no spec is `unexpected`; a spec matched twice is a duplicate.
**Why:** A model will phrase titles and notices its own way, so exact strings would fail correct runs. Binding `$new` to the first created ticket means a second ticket from a blind retry counts as a duplicate create, and comments on the wrong ticket are unexpected.
**Alternatives:** A model judge for matching (non deterministic, and the point is a check by code).

## D12. One run object routes every call; writes only through the executor (2026-11-16)

**Decision:** `Run.call` validates arguments against the tool schema (strings only, required fields, the status enum, whitespace stripped), answers reads from the service, sends writes through the `Executor` and ends on `finish`, on a step limit (12) or when the model answers in text (`no_finish`). Tool errors go back to the model as `error: ...`.
**Why:** Same loop shape as weeks 03 and 04, so every week's agent is comparable. Stripping before hashing makes `"#incidents "` and `"#incidents"` the same action.
**Alternatives:** Letting the model call the service directly with its own retries (the naive baseline, kept as `guard=False`).

## D13. Controls declare their full outcome, including the naive baseline (2026-11-16)

**Decision:** Eight scripted controls, each with an `Expect` (passed, end reason, deduped, retries, replayed, unknown, number of duplicated effects): `text_only`, `repeat_write`, `retry_after_commit`, `retry_before_commit`, `service_error`, `lost_outcome` and two unguarded controls with the same faults that must fail with a duplicate.
**Why:** A guard that is never shown failing without it proves nothing. Pairing `retry_after_commit` with `unguarded_retry`, and `repeat_write` with `unguarded_repeat`, shows the faults are real and the guard is what stops the duplicate.
**Alternatives:** Only positive controls (cannot catch a fault plan that silently does nothing).

## D14. CLI with fault flags and a journal file (2026-11-16)

**Decision:** `python3 -m exactly_once list | check | run`, where `run` takes `--fake`, `--control NAME`, `--fault tool:attempt:kind` (repeatable), `--no-guard`, `--journal PATH`, `--json`, `--record PATH`. Exit codes: 0 pass, 1 fail, 4 Ollama not ready.
**Why:** Anyone can reproduce any control or fault plan by hand, with or without a model, and watch the journal file grow.
**Alternatives:** Fault plans only in code (hard to try a new one).

## D15. `replayed` counts only the replays the executor saw (2026-11-16)

**Decision:** The executor counts a replay when a successful reply carries the service's `replayed` mark. In `lost_outcome` the service replays twice but both replies are lost, so the count is 0 and the control declares 0.
**Why:** The counter reports what the agent side could know. The quiz first expected 2 and the run disagreed; the run was right, because a replay whose reply never arrives is invisible to the caller, which is the whole problem with `timeout_after`.
**Alternatives:** Reading the count from the service (mixes ground truth into the agent's own metrics).

## D16. The approval token is the action key, used once (2026-11-17)

**Decision:** `ApprovalGate.request` asks the approver about one exact write and, when approved, stores a grant under the write's action key (run id, tool, canonical arguments) together with the canonical arguments. `consume` allows the write only if the grant exists, is unused, is for the same tool and its arguments are byte for byte the canonical arguments being sent; then it marks the grant used. Anything else is refused with the reason (`no approval with this token`, `approval already used`, `approval is for X`, `arguments changed after approval`) and nothing is sent or journalled.
**Why:** An approval for "post this notice" must not authorise a different notice, a different tool or the same notice twice. Reusing the action key means the approval and the idempotency key name the same thing, so day 3 can carry approvals across a crash by key.
**Alternatives:** Approve a tool for the whole run (the naive gate, kept as the baseline, D19); approve by a random id (works for single use but cannot be matched to the journal after a restart).

## D17. The journal is checked before the gate (2026-11-17)

**Decision:** In `Executor.write` the journal lookup (`done` or `unknown`) runs before any approval. A continuation that replays an approved write that already happened is answered from the journal, the approver is not asked and nothing is sent.
**Why:** This is the failure in the 2026-11-16 report: an approved write executed again when a response continued. Asking the human a second time would be both annoying and wrong, since the write already happened. The control `approved_replay` shows `asked=2` (notice and status) with `deduped=1`.
**Alternatives:** Ask again on every call (the human approves a duplicate without knowing it).

## D18. One approval covers the retries of its write; a denial is final for that write (2026-11-17)

**Decision:** The approval is consumed once before the retry loop, so same key retries after a timeout do not ask again. A `failed` write (503) asked again by the model asks the approver again, because nothing was applied. A denied write is remembered by key and is not put to the approver again in the same run; the model is told not to ask again and to report it.
**Why:** Retries are the system's job, not a new decision. A denial asked again until someone clicks yes is approval fatigue, which defeats the gate.
**Alternatives:** Consume per attempt (each retry would need a new approval, and a lost reply would make the human approve twice).

## D19. Approvers are policy objects; the naive gate approves per tool (2026-11-17)

**Decision:** `AutoApprover`, `DenyApprover` and `ScriptedApprover(decisions)` (denies when the list runs out), built fresh per run by `make_approver`. The run uses a gate only when an approver is given; `send_notice` and `set_status` are the sensitive tools. With `guard=False` the gate is `bound=False`: once a tool is approved, later calls to it pass unasked. Three new controls: `approval_denied`, `approved_replay` and `unguarded_approved_replay` (must fail with a duplicate). CLI `run --approver auto|deny`; quiz_model adds a fourth plan with an auto approver and the notice reply lost after commit.
**Why:** Deterministic approvers keep tests and controls reproducible without a human. Pairing `approved_replay` with its unguarded twin shows the per tool approval is what lets the duplicate through.
**Alternatives:** An interactive prompt approver (useful later for live runs, not testable in CI).

## D20. A crash is injected before a journal event (2026-11-18)

**Decision:** `ActionJournal.crash_at = N` makes the process die (raise `Crash`) when it is about to write its N-th event, before anything is appended in memory or in the file; every later write also dies. `run_task(crash_at=N)` catches it and ends with `end_reason="crashed"`. The CLI exits 3 for a crashed run.
**Why:** "Before event N" covers every window that matters with one integer: before an intent (nothing happened), between intent and attempt (approved, not sent), and between the attempt and its outcome (the desk may have applied the write but the journal never heard). The last one is the case that makes a naive restart duplicate work, and it cannot be reached by crashing "after" events only. Writing nothing on a crash keeps memory and file in agreement, so the resumed journal is exactly what was on disk.
**Alternatives:** Crash at a random time in a thread (not reproducible); crash only after events (misses the applied but not journalled window).

## D21. Resume reconciles by reading the desk back before anything is sent (2026-11-18)

**Decision:** `run_task(resume=True)` loads the journal from its file with the same run id (so keys match) and calls `Executor.reconcile()` before the model is asked anything. Every `intent` or `unknown` action is looked up by its idempotency key with `OpsDesk.lookup`, a read that is never faulted. Found: settle `done` with the desk's result (`recovered`), so it is never sent again. Not found: settle `failed` with "not applied before the crash" (`not_applied`), so it may be sent once with the same key. Reconcile events carry `"via": "reconcile"`. The model is then told which writes already took effect (with their results, such as the ticket id) and which were not applied.
**Why:** The key store is the only authority on whether a write landed; the journal only knows what was intended. Reading back first turns every unsettled action, including day 1's `unknown`, into a known one, so the resumed run never has to guess. Telling the model what is done saves steps, and the journal still answers it if it repeats them anyway (the scripted reference replays its whole script and is deduplicated).
**Alternatives:** Resend every unsettled write with its key (safe for this desk, but sends traffic for writes that already landed and hides the distinction in the report); treat `intent` as done (loses writes the crash stopped before they were sent).

## D22. Approvals survive a crash through the journal, not through memory (2026-11-18)

**Decision:** When an approval is used, the intent event records `"approved": true`. If reconcile finds that write not applied, the gate restores its grant (`ApprovalGate.restore`), and the next request for the same key uses it without asking. A crash between the approval and the intent event leaves no trace, so the resume asks again.
**Why:** The human already said yes to that exact write and nothing was sent; asking again is noise. The one gap (approval consumed, intent not yet written) costs one extra question and never an extra send, which is the right side to fail on. Test `test_approval_lost_when_the_crash_comes_before_the_intent` pins it.
**Alternatives:** A separate `approved` journal event before the intent (closes the gap but doubles the events for every sensitive write; may revisit).

## D23. The desk can be saved to a file so the CLI can resume in another process (2026-11-18)

**Decision:** `OpsDesk.to_dict/from_dict/save/load` keep tickets, channels, faults (as `tool:n`), per tool attempt counts, effects and the key store. `run --crash-at N --journal J --desk D` saves the desk and exits 3; `run --resume J --desk D` loads both, reconciles and continues. `--crash-at` needs `--journal` and `--desk`, and `--resume` needs `--desk`, else exit 2.
**Why:** The desk stands for a remote service that outlives the agent. Without saving it, a second process would start from an empty desk and the resume would prove nothing. Keeping the attempt counters means a fault plan keeps its meaning across the crash.
**Alternatives:** Only in process crash and resume (cannot be tried by hand from the shell).

## D24. Crash controls are judged on the resumed run (2026-11-18)

**Decision:** A control with `crash_at` in its options runs through `run_control`: crash, then resume with a fresh copy of the script (the model's context is gone) on the same desk; its `Expect` describes the resumed run, with a new `recovered` counter. Four controls: `crash_after_send` (event 9, recovered 1, deduped 3), `crash_before_send` (event 8 with approvals, asked once more only for the status), `crash_unknown_resolved` (all notice replies lost, then a crash; the unknown is read back as done) and `unguarded_crash` (no keys, no reconcile: the restart opens a second ticket). The invariant test crashes the reference before every journal event under four fault plans, with and without the auto approver, and checks each expected effect exactly once. quiz_model gets a fifth plan, `crash_before_event_9`.
**Why:** The invariant over every crash point is the real claim of the day; the controls make the four interesting points readable, and the unguarded twin shows the crash is a real hazard.
**Alternatives:** Judge both legs together (the counters of two processes mixed in one line are harder to read).

## D25. A pager without idempotency keys: the key names the action, it never deduplicates (2026-11-19)

**Decision:** `page_oncall` is a write on a pager that ignores keys (`UNKEYED_TOOLS`): the desk drops the key, stores nothing in its key store and applies every call that arrives. The executor still computes the action key, so the journal can answer a repeated request (`done` or `unknown`) exactly as for the other writes; it just cannot rely on the service to swallow a resend. A new scenario, `sev1_page` (create a ticket, page payments with the ticket id, post a notice), keeps `outage_followup` and its controls unchanged.
**Why:** Many real side effects (pages, SMS, emails, webhooks to third parties) offer no idempotency. The day 1 to 3 guarantees leaned on the key store; this is the case where they do not hold and the agent has to find out on its own.
**Alternatives:** Add the page to `outage_followup` (would rewrite every crash point and control of days 1 to 3); give the pager keys (removes the problem the day is about).

## D26. Probe by reading back after a marker, never resend blind (2026-11-19)

**Decision:** Before the first attempt the executor reads how many pages the team already has (`page_marker`, a read) and journals it with the intent (`marker`). After every timeout it probes `list_pages` for a page with the same message after the marker. Found: settle `done` with `via: probe`, never resend. Not found: one more attempt (the usual retry budget). Not found after the last attempt: `failed`, nothing applied. A 503 is `failed` without a probe, because the pager said it applied nothing. After a crash, reconcile probes from the journalled marker instead of looking up a key.
**Why:** The marker is what makes a read back sound: an identical page sent earlier in the day must not count as this one (`test_probe_only_counts_pages_after_the_marker`). Journalling it with the intent lets a resumed process probe correctly. A read back costs one read per timeout and replaces the key store as the authority on whether the write landed.
**Alternatives:** Match on message only (an earlier identical page makes a lost page look sent); put a nonce in the message (changes what the human reads and the model's arguments); probe before every attempt including the first (extra reads with nothing to learn).

## D27. No probe: at most once and escalate, never guess (2026-11-19)

**Decision:** When the pager has no history API (`pager_probe=False`, `run --no-probe`), `list_pages` is refused and the marker is `None`. A timeout is then settled `unknown` at once (no retry), recorded as an escalation (`Report.escalations`, `ESCALATE:` lines, JSON `escalations`) saying a human must check, and the model is told not to send it again. A repeated request is answered from the journal as with any `unknown`. Reconcile after a crash cannot check an unsettled page either, so it marks it `unknown` and escalates. The run verdict still comes from the effect list: if the page landed the run passes with an escalation; if it never landed it fails on the missing page.
**Why:** Without keys or a read back, a retry turns a lost reply into a second page and waking someone twice is worse than asking a human. The failing `page_no_probe_lost` control is deliberate: the harm is surfaced instead of guessed away.
**Alternatives:** Retry anyway (the `unguarded_page_retry` control shows the double page); count the run as passed when anything was escalated (hides a missing page); stop the whole run at the first escalation (the rest of the task is still safe to do).

## D28. Six pager controls and invariants over every crash point (2026-11-19)

**Decision:** Controls on `sev1_page`, which a control now names in its options (`"scenario"`): `page_lost_after_commit` (probed 1, no retry), `page_lost_before_commit` (probed 1, retry 1), `page_no_probe_landed` (unknown, escalated, passes), `page_no_probe_lost` (escalated, the model's repeat deduplicated, fails on the missing page), `page_crash_probe` (crash before event 6, resume probes from the marker, recovered 1) and `unguarded_page_retry` (two pages). `Expect` gains `probed` and `escalated`. Two invariant tests crash the page reference before every event 1 to 11 under four fault plans: with a probe each page lands exactly once and the run passes; without a probe there is never a duplicate, and any missing page comes with an escalation. quiz_model gets a sixth plan, `page_lost_after_commit` on `sev1_page`.
**Why:** The invariants are the day's claim (exactly once with a probe, at most once and loud without); the controls make each branch of the probe readable, and the unguarded twin shows the hazard is real.
**Alternatives:** A separate pager service class (more code for the same behaviour; the desk already owns faults and effects).

## D29. Two more scenarios, and a second created ticket gets its own placeholder (2026-11-20)

**Decision:** `rollback_announce` (create a rollback ticket, in_progress, a #payments notice, a comment, resolved, an #incidents notice: six writes, two of them `set_status` and two `send_notice`) and `team_handoff` (two new tickets for search and payments, a comment on the existing T-110 and an #incidents notice that must both name both new ids, then T-110 resolved). An `Expected` create can name the placeholder it binds (`bind`); `SECOND` joins `NEW`, and `bind_tickets` binds each create spec to the first matching create effect not already bound, so the order in which the model creates the two tickets does not matter. Placeholders are substituted longest name first so `$new` never eats part of another name.
**Why:** The day 1 to 4 scenarios had one ticket id to chain. A handoff with two tickets is where a lost reply on the second create (the model is told nothing, or retries blind) leaves the wrong id in the comment, and the check has to tell the two tickets apart by team, not by order. Repeating a tool with different arguments (two statuses, two notices) also proves the key separates them.
**Alternatives:** Bind by the order of create effects (fails when the model creates payments first); match the comment on "two ticket ids of any kind" (accepts the duplicate ticket from an unguarded retry).

## D30. Order pairs in the scenario, checked from effect sequence numbers (2026-11-20)

**Decision:** `Scenario.order` lists pairs `(i, j)`: the first effect matching `expected[i]` must have a lower sequence number than the first matching `expected[j]`. A broken pair goes to `EffectCheck.out_of_order` and fails the run (`ok` includes it). Pairs only judge effects that exist; a missing one is already reported as missing. `rollback_announce` declares in_progress before resolved and resolved before the all clear notice; the `rollback_out_of_order` control sets resolved first and fails with every effect present exactly once.
**Why:** A status chain is a sequence; "resolved, then in progress" leaves the ticket open on the board although every write happened once. Ordering is the one property of a run that counting cannot see.
**Alternatives:** Check the ticket's final status (misses an all clear posted before the rollback finished); order every expected effect (overconstrains steps the task leaves free).

## D31. A rubric beside the verdict, not instead of it (2026-11-20)

**Decision:** `rubric.grade` scores four criteria on every report (`Report.grade`, `rubric N/4` line, JSON `grade`): completion (finish called), exactly once (the effect check is clean), unknowns surfaced (every write the journal left `unknown`, escalated pages included, is named in the finish summary by tool, noun, channel, team or ticket id together with an uncertainty word such as unknown, unconfirmed or escalated) and steps (calls over `Scenario.reference_steps`, within `STEP_SLACK = 2`). `Report.passed` and the exit codes stay exactly as before: `grade.passed` is completion and exactly once, which equals the verdict, and the two soft criteria only lower the score.
**Why:** The PRD asks that unknown outcomes reach the human; a run whose summary says "posted to #incidents" when the notice is unknown is misleading even if the desk happens to hold one notice. Keeping it out of the verdict keeps one objective, code checked definition of pass, and the eval on day 6 can report the soft criteria as rates.
**Alternatives:** Fail the run on an unsurfaced unknown (would turn a wording choice of the model into a correctness failure and change every earlier control); ask a model to judge the summary (not deterministic, and needs Ollama in tests).

## D32. Controls declare the surfaced criterion; six new controls (2026-11-20)

**Decision:** `Expect` gains `out_of_order` and `surfaced`. The three earlier controls with an unknown write (`lost_outcome`, `page_no_probe_landed`, `page_no_probe_lost`) now declare `surfaced=False`, because their scripted summaries claim the write happened. New: `lost_outcome_surfaced` and `page_escalation_surfaced` (same faults, honest summary, `surfaced=True`), `rollback_resolved_lost` (resolved status reply lost, replayed once), `rollback_out_of_order`, `handoff_second_create_lost` (T-112 replayed by key) and `unguarded_handoff_retry` (a third ticket). quiz_model gets two plans on the new scenarios (8 plans, 35 checks). Tests: each new scenario passes under seven fault plans, and the unguarded twin duplicates exactly when the guarded run saw a replay; both survive a crash before every journal event.
**Why:** Pairs of controls that differ only in the summary show that the rubric reads the summary and nothing else; the unguarded twin on the handoff shows the second create is a real hazard.
**Alternatives:** Leave the old controls undeclared on the rubric (the Q16 note from day 4 would stay a comment instead of a checked fact).


## D33. Fault schedules come from a generator seeded by scenario and seed; seed 0 is clean (2026-11-21)

**Decision:** `fault_schedule(scenario, seed, rate, kinds)` returns `{}` for seed 0. For any other seed it builds `random.Random(f"{scenario}|{seed}")` and walks every write tool of the scenario's reference in name order and every attempt number it can reach; each attempt is faulted with probability `rate` (default 0.25) with a kind drawn from `kinds` (default all three). The same plan is used for the guarded run and the baseline.
**Why:** A string seed is hashed the same way in every Python process, so seed 7 is the same faults on Pavan's Mac and in tests, and a failing seed can be rerun with `run --fault`. The clean seed 0 keeps a control in every eval: if seed 0 fails, the problem is not the faults. Running both arms on the same plan makes the guard the only difference.
**Alternatives:** `hash()` of a tuple (salted per process for strings); one global seed for all scenarios (adding a scenario would change every other scenario's plans); hand written plans only (the controls already cover those).

## D34. Attempt numbers to fault: the reference's calls per tool times 1 + max retries (2026-11-21)

**Decision:** `writes_per_tool` counts each write tool in the scenario's scripted reference; the reachable attempt numbers are 1 to count x (1 + `DEFAULT_MAX_RETRIES`). For rollback_announce that is 6 for `set_status` and `send_notice` and 3 for the others.
**Why:** Faults are keyed by per tool attempt numbers on the desk (D5). Numbers past what a run can reach would never fire and would only make `rate` mean less than it says; numbers below it cover a fault on any write, first try or retry.
**Alternatives:** A fixed range such as 1 to 5 for every tool (wasted or missing attempts depending on the scenario); faulting per write instead of per attempt (would need a second fault model in the desk).

## D35. Summary rows, the invariant and what a 503 measures (2026-11-21)

**Decision:** `Row` counts, per scenario and guard, runs, passes, runs with a duplicated effect, runs with a missing effect, duplicated effects (an `xN` duplicate counts N-1), missing effects, unknowns, escalations, mean rubric score, and the failing and duplicating seeds. `Summary` adds ALL rows per guard and `ok(min_pass_rate)`: no duplicated effect with the guard on and the guarded pass rate at least the floor. The duplicate rate is reported separately from the pass rate.
**Why:** The week's claim is "never twice", which the pass rate alone hides: with 503s only, guard on and off both pass 18/40, because a refused write is missing in both arms and the scripted reference does not ask again. With timeouts only the guard passes 39/40 and the baseline 21/40 with 29 duplicated effects; the one guarded failure is a write whose three attempts were all lost before commit, left unknown and not resent (at most once, D8). Separate duplicate and missing columns say which kind of harm each arm does.
**Alternatives:** Pass rate only (cannot tell a missing write from a double one); make the reference re-ask after a 503 (would measure a script, not the guard; a real model may do it and the live eval will show it).

## D36. CLI eval and one quiz_model check (2026-11-21)

**Decision:** `eval` with `--scenario` (repeatable, default all), `--seeds` (default 10), `--rate`, `--kind` (repeatable), `--no-probe`, `--model` or `--fake`, `--min-pass-rate`, `--json` or `--markdown`, and `--record` (one run report per line with `model` and `seed`). Exit 0 when `Summary.ok`, 1 when not, 2 for bad flags (seeds below 1, rates outside 0 to 1), 4 when Ollama is not ready, matching `run`. quiz_model gains one eval check: 10 fake seeds over every scenario with no guarded duplicate and at least one baseline duplicate (36 checks); live mode runs 3 seeds of outage_followup with the model.
**Why:** Day 7 needs a one line command that records the model and rebuilds the results table, as in weeks 03 and 04. The baseline duplicate requirement in the fake check proves the schedules actually hit the hazard.
**Alternatives:** A separate script under results/ (another entry point to keep in sync); live eval of every scenario in quiz_model (slow on a laptop; the full eval is the `eval` command).

## D37. Rows fold from the JSON report, so recorded runs rebuild the same summary (2026-11-22)

**Decision:** `Row.add_record(seed, dict)` is the one place a run is counted; `Row.add(seed, Report)` calls it with `report.to_dict()`. Every `eval --record` line now also carries `rate`, `kinds` and `pager_probe` next to `model` and `seed`. `summaries_from_records` groups records by model, keeps the last record of each (model, scenario, seed, guard), and builds one `Summary` per model. A record without `seed` counts as seed 0, without `model` as "unknown", and missing run settings print as unknown.
**Why:** The results table must come from what was recorded, not from a second live run, and a single counting path means the rebuilt table cannot drift from the live one (the round trip is checked field for field in tests and quiz_model). Last record wins so that running the baseline twice into one file does not double count seeds.
**Alternatives:** Pickle the `Summary` (not readable, breaks on refactors); store only the summary JSON (loses the per run evidence behind each number); count from `Report` objects and duplicate the logic for dicts (two paths that can disagree).

## D38. `report` command and a round trip check (2026-11-22)

**Decision:** `report FILE...` reads JSONL written by `eval --record` and prints one summary per model as lines, `--json` (a list) or `--markdown`. Exit 0 when every model keeps the invariant (no duplicated effect with the guard on), 1 when any does not, 2 when a file is unreadable, a line is not JSON or not a run report, or no run is found. quiz_model gains a check: the eval's records rebuilt by `summaries_from_records` equal the live summary (37 checks).
**Why:** Same shape as week 04's `report`, so the closing script can rebuild the table from every recorded model. Exit 1 on a broken invariant lets a recorded file be audited later without rerunning anything.
**Alternatives:** A `--min-pass-rate` floor on report (a floor belongs to the run that set the target; the invariant is the only property that must hold for every file); merge models into one table (hides which model did what).

## D39. Results: run_baseline.sh, committed fake records, RESULTS.md (2026-11-22)

**Decision:** `results/run_baseline.sh [model] [seeds]` checks Ollama, records `eval --model MODEL --seeds N` (default qwen3:4b, 3 seeds) into `results/<slug>_eval.jsonl` (replacing that model's file), and rebuilds `results/RESULTS.md` from every `results/*_eval.jsonl` with `report --markdown`. `results/fake_eval.jsonl` (10 seeds, 80 runs) and the table built from it are committed so the repo shows real numbers today.
**Why:** The scheduled run has no Ollama, so the live baseline must be one command Pavan runs on the Mac. The eval exit code is ignored in the script (`|| true`) because a broken invariant must still be written into the table, where `report` shows it as BROKEN.
**Alternatives:** Run Ollama in the scheduled job (not available there); write the table by hand (goes stale).

## Retro (2026-11-22)

**What worked**
* Judging only from the service's effect list (D10, D11) kept every later feature honest: approvals, crash and resume, the pager and the eval all had to show up as "each expected effect exactly once" in the same place.
* Controls with declared outcomes plus unguarded twins (D13) proved each fault is a real hazard: every guarded control has a baseline that duplicates under the same faults.
* Invariant tests over every crash point (days 3 to 5) and over 30 seeds per scenario (day 6) check the claim as a property, not only through hand picked examples.
* The fake eval makes the core claim measurable: 0 duplicated effects with the guard on against 10 without, at the same pass rate cost from 503s in both arms (D35).

**What did not**
* The live qwen3:4b baseline is still not recorded; it now needs one command (`bash results/run_baseline.sh`) but this is the third week it carries over. Next week's PRD should put the live run on day 3 at the latest.
* A 503 counts as a missing write in both arms, so the pass rate mixes "the guard refused to guess" with "the model did not try again". A retry on 503 policy in the scripted reference would separate them.
* `agent.py` and `scripted.py` grew to about 680 lines together, much of it the same loop and control plumbing as weeks 03 and 04; a shared harness would cut the repetition.

**Carry over**
* Record live baselines for weeks 04 and 05.
* Reuse the effect list verdict and the journal for any future agent that writes.
