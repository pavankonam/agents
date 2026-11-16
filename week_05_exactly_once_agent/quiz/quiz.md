# Self Quiz: Exactly Once Agent

Each day the automation answers these from memory, then checks the answer against the code and docs. A FAIL means either the answer or the docs were wrong, and it gets fixed the same day.

## Day 1 (2026-11-16)

**Q1. Guard on, fault `create_ticket:1:timeout_after`. How many tickets exist afterwards, which id does the model see, and what are the executor counters?**
Answer: One new ticket, T-101. The first attempt is applied and its reply lost; the retry carries the same key, the service returns the stored `{"ticket_id": "T-101"}` with `replayed`, and the model sees `create_ticket done as act_001 after 2 attempts: {"ticket_id":"T-101"}`. Counters: retries 1, replayed 1, deduped 0.
Verified: `OpsDesk.write` checks `_by_key` before `_apply` and raises the `timeout_after` fault after storing; `Executor.write` retries with `send_key`. Test `test_timeout_after_commit_is_retried_with_the_same_key`; control `retry_after_commit` OK in `quiz_model.py --fake` on 2026-11-16 (journal `act_001 ... done after 2 attempt(s)`). **PASS**

**Q2. Same fault with `--no-guard`. What does the effect check report, and why is the extra ticket a duplicate rather than unexpected?**
Answer: Two `create_ticket` effects (T-101 and T-102), so `create_ticket(team~'payments', title~'postmortem inc-42') x2` is a duplicate and the run fails even though it finished. Both effects match the create spec, and `$new` binds to the first match (T-101), so neither is unexpected. The model was told T-102.
Verified: `check_effects` binds `new_id` from the first matching create effect and marks a spec with more than one hit as a duplicate (D11). Run on 2026-11-16 printed effects `#1 ... T-101`, `#2 ... T-102` and the duplicate line with `unexpected: []`; control `unguarded_retry` expects `duplicates=1`. **PASS**

**Q3. The model calls `send_notice(channel="#incidents", text="hi")`, then `send_notice(channel="#incidents ", text=" hi")`. How many notices are posted?**
Answer: One. `validate` strips both strings, so both calls hash to the same key, and the second is answered from the journal with `already done as act_001 ... (same write, not repeated)`; deduped is 1.
Verified: `validate` calls `.strip()`; `action_key` hashes canonical sorted JSON. Test `test_whitespace_variant_of_a_write_is_still_a_duplicate`. **PASS**

**Q4. Faults `send_notice` attempts 1, 2 and 3 all `timeout_after`. How many notices are applied, what is the journal status, and what is the `replayed` counter?**
Answer given: one notice applied, journal `unknown` after 3 attempts, and replayed 2 (the service answered attempts 2 and 3 from its key store).
Verified: the first two parts hold (`act_003 send_notice ... unknown after 3 attempt(s)`, one `send_notice` effect). The counter is **0**, not 2: the executor only counts a replay on a reply it receives, and both replayed replies were lost. **FAIL**, fixed the same day: the `lost_outcome` control now declares `replayed=0`, `Expect.replayed` is commented as "replays the executor saw", and D15 records why. Test `test_all_attempts_lost_is_unknown_and_never_resent` checks 3 service attempts and 1 effect.

**Q5. The first `send_notice` gets a 503 and the model asks for the same notice again. How many journal actions and attempts are there for it?**
Answer: One action (`act_003`) with 2 attempts, ending `done`. The 503 settles it `failed` with "nothing was applied"; asking again finds the key as `failed`, so the executor reuses the entry (`begin` resets it to `intent`) and sends it; one notice is applied.
Verified: `Executor.write` only short circuits on `done` or `unknown`; `ActionJournal.begin` reuses an existing key. Test `test_service_error_is_failed_and_may_be_asked_again`; journal line `act_003 send_notice ... done after 2 attempt(s)`. **PASS**

Day 1 result: 4/5 PASS, 1 FAIL (Q4) fixed in the control and the docs.
