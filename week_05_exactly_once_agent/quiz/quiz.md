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

## Day 2 (2026-11-17)

**Q6. Auto approver, fault `send_notice:1:timeout_after`. How many times is the approver asked for the notice, and what are retries and replayed?**
Answer: Once. The approval is consumed before the retry loop, so the same key retry does not ask again; retries 1, replayed 1, one notice applied. Over the whole reference run the approver is asked 2 times (notice and status).
Verified: `Executor.write` calls `gate.consume` once before `for attempt in ...`. `run --fake --approver auto --fault send_notice:1:timeout_after` printed `retries 1, replayed by service 1` and `approvals: asked 2, denied 0, refused 0` with one `approval used` line per tool. Test `test_retry_after_commit_uses_the_one_approval`; quiz_model plan `approved_notice_lost_after_commit` PASS. **PASS**

**Q7. Control `approval_denied` (scripted approver deny then approve, the model sends the notice twice). What happens to the second notice call, how many journal actions are there, and why does a finished run fail?**
Answer: The second call is not put to the approver: the gate logs `denied earlier, not asked again` and returns `denied`, so asked 2 (notice, status), denied 1, refused steps 2. The journal has 3 actions (create, comment, status) because a denied write is never journalled. The run finished but fails on `missing: send_notice(...)`; the scripted summary still claims the notice was posted, which the verdict ignores (D10).
Verified: `ApprovalGate.request` returns None for a key in `denied_tokens` before `asked += 1`; the run printed exactly those lines and three `journal act_00N` lines. **PASS**

**Q8. A token is granted for `send_notice(#incidents, "hi")`, and the executor is called with the same token but text `"hi, also page everyone"`. What is returned, what is journalled, and can the token still be used?**
Answer: Status `refused` with `arguments changed after approval; nothing was sent`; nothing is journalled and no effect is applied; `gate.refused` is 1. The grant was not consumed, so the original write with that token still goes through, once.
Verified: `consume` compares the stored canonical arguments with the ones sent and returns the reason before `grant.consumed = True`; the gate runs before `journal.begin`. Test `test_changed_arguments_after_approval_are_refused_and_not_sent`. **PASS**

**Q9. Guard off with the auto approver, the model sends the same notice twice (`unguarded_approved_replay`). How often is the approver asked, and how many notices are posted?**
Answer: Asked 2 times in total (the first notice and the status); the second notice passes unasked because `send_notice` was approved earlier in the run, so two notices are posted and the run fails with one duplicate.
Verified: with `bound=False`, `request` returns the token without asking when the tool is in `approved_tools`, and `consume` allows everything. The control printed `approval send_notice unguarded-004: passed, send_notice was approved earlier in the run` and `DUPLICATE: send_notice(...) x2`; declared `asked=2, duplicates=1`. **PASS**

Day 2 result: 4/4 PASS.

## Day 3 (2026-11-18)

**Q10. Reference run, guard on, `--crash-at 9`. What is on the desk and in the journal when it dies, and what does `--resume` do with the notice?**
Answer: The desk holds three effects (ticket T-101, the comment, the notice); the journal has create and comment `done` and the notice as `intent after 1 attempt` with no outcome, because the crash came after the desk applied it and before the `done` event. The resume looks the notice key up on the desk, finds it and settles it `done` via reconcile (recovered 1, not applied 0). The scripted model replays its whole script, so create, comment and notice are answered from the journal (deduped 3), only the status is sent, and the run passes with four effects.
Verified: `run --fake --crash-at 9` printed `crashed: crash before journal event 9`, three effects and `act_003 send_notice ... intent after 1 attempt(s)`, exit 3; `run --fake --resume` printed `reconciled act_003 send_notice was intent: the desk has it, done {...}` and `deduped 3`, exit 0. Control `crash_after_send` and `test_cli_crash_then_resume_from_files`. **PASS**

**Q11. Auto approver, crash before event 7. How many times is the approver asked over both runs, and can the notice be posted twice?**
Answer: Three times: once in the first run (the notice was approved and its grant consumed, then the process died before the intent event), then the notice again and the status in the resumed run. The notice is posted once, because nothing was sent before the crash. This is the gap D22 accepts: one extra question, never an extra send. With a crash before event 8 instead, the intent carries `approved`, the approval is restored and only the status is asked.
Verified: `test_approval_lost_when_the_crash_comes_before_the_intent` asserts asked 1 then 2 and a pass; `test_approval_used_before_the_crash_is_restored_not_asked_again` gives the resume a scripted approver with a single approve and still passes. **PASS**

**Q12. `unguarded_crash` (no guard, crash before event 4). Which effects exist after the resume, and which journal keys?**
Answer: Two tickets (T-101 from the first run, T-102 from the restart), then the comment, notice and status, all on T-101 because the script names T-101. The check reports `create_ticket ... x2` as a duplicate and the run fails. There is nothing to reconcile without keys. The journal keys stay unique (`unguarded-001` to `unguarded-005`) because the executor starts counting after the loaded actions.
Verified: `run --control unguarded_crash` printed effects #1 to #5 as above, `DUPLICATE: create_ticket(...) x2` and keys `unguarded-001` to `unguarded-005`; `Executor._calls` starts at `len(journal.actions)`. **PASS**

**Q13. `crash_unknown_resolved` declares `retries=0` and `unknown=0`, although every notice reply was lost twice over. Why?**
Answer: The Expect describes the resumed run only (D24). The two retries and the `unknown` happened in the first run; the resume reads the key back from the desk, settles the notice `done` (recovered 1), and the replayed notice is deduplicated, so the second process makes no retry and ends with no unknown action.
Verified: the control printed `writes: deduped 3, retries 0, ... unknown 0` and `reconciled act_003 send_notice was unknown: the desk has it`; `run_control` returns the second report when the crash fired. **PASS**

Day 3 result: 4/4 PASS.

## Day 4 (2026-11-19)

**Q14. `sev1_page`, guard on, `page_oncall:1:timeout_after`, probe available. How many pages are sent, how many attempts and probes, and what is journalled?**
Answer: One page. The first attempt lands and its reply is lost; the executor probes `list_pages` for the same message after the marker (0), finds page 1 and settles the action `done` with `via: probe`. No retry (retries 0, probed 1), and the model is told the reply was lost but the page was confirmed by reading the pager back.
Verified: control `page_lost_after_commit` declared `probed=1` and matched; `test_lost_reply_is_read_back_not_resent` asserts one page, `marker == 0` and `via == "probe"`. **PASS**

**Q15. The team already had an identical page earlier in the day; then this run's first attempt is lost before it lands. Does the probe mistake the old page for this one?**
Answer: No. The marker is 1 (the old page), and the probe only looks at pages after it, so it finds nothing and one retry sends the page: two pages on the pager in total, one from this run, status `done` after 2 attempts.
Verified: ran the executor on a desk with one earlier page and `page_oncall:2:timeout_before`: `done ... after 2 attempts: {"page_no":2}`, probed 1, retries 1, marker 1, two pages. `test_probe_only_counts_pages_after_the_marker`. **PASS**

**Q16. `page_no_probe_lost`: no history API, the page is lost before it lands, and the model asks for the page twice. What happens and why does the run fail?**
Answer: The first timeout is settled `unknown` at once without a retry, and the report lists one `ESCALATE` line. The model's second page request hits the journal (`unknown`) and is not sent (deduped 1). No page was ever applied, so the effect check reports the page missing and the run fails. The summary from the script still claims payments was paged, which the day 5 rubric (unknown outcomes surfaced in the finish summary) is meant to catch.
Verified: `run --control page_no_probe_lost` printed `deduped 1, ... unknown 1, probed 0`, one `ESCALATE:` line, effects #1 create and #2 notice only, and `missing: page_oncall(...)`. **PASS**

**Q17. `page_crash_probe` crashes before journal event 6. What is on the pager and in the journal at the crash, and how does the resume settle the page?**
Answer: Events 1 to 3 are the ticket (intent, attempt, done), 4 is the page intent with `marker: 0`, 5 its attempt; the page landed, but the crash came before `done`. The resume reconciles the page by probing the pager after marker 0, finds page 1 and settles it `done` (recovered 1, probed 1). The replayed script's create and page are answered from the journal (deduped 2), only the notice is sent, and the run passes with one page.
Verified: `run --control page_crash_probe` printed `deduped 2, ... probed 1`, `recovered 1, not applied 0` and `reconciled act_002 page_oncall was intent: the desk has it, done {"page_no":1,"team":"payments"}`. **PASS**

Day 4 result: 4/4 PASS.

## Day 5 (2026-11-20)

**Q18. `team_handoff`, guard off, `create_ticket:1:timeout_after`. Which tickets exist, what do `$new` and `$second` bind to, and what does the effect check report?**
Answer: The search create lands and its reply is lost, the blind retry makes a second search ticket, then payments gets the next id: T-111 and T-112 (search), T-113 (payments). `$new` binds to T-111 (first search match) and `$second` to T-113 (the payments create). The scripted comment and notice name T-111 and T-112, so both are reported missing (they do not name T-113) and also unexpected, and the search create is a duplicate x2. The run fails with rubric 3/4.
Verified: `run --scenario team_handoff --fake --fault create_ticket:1:timeout_after --no-guard` printed effects #1 to #6 with those ids, two `missing:` lines, `DUPLICATE: create_ticket(team~'search', title~'inc-45') x2`, two `unexpected:` lines and `rubric 3/4`. `bind_tickets` skips effects already bound. **PASS**

**Q19. Control `rollback_out_of_order` sets resolved before in_progress. Every expected effect lands once. Does the run pass, what is the rubric score and the CLI exit code?**
Answer: It fails: the order pair (in_progress, resolved) is broken, so `out_of_order` has one line naming #5 and #2, `EffectCheck.ok` is false, exactly once is NO in the rubric, score 3/4, exit 1. The second pair (resolved before the #incidents notice) holds, since resolved is #2 and the notice #6.
Verified: `run --control rollback_out_of_order` printed `OUT OF ORDER: set_status(... 'in_progress') (#5) must come before set_status(... 'resolved') (#2)` and `rubric 3/4`; `test_cli_runs_new_scenarios_and_prints_the_rubric` asserts exit 1 and `grade.score == 3`. **PASS**

**Q20. `lost_outcome` finishes with "...posted to #incidents and set it in progress." while the notice is `unknown`. Is the unknown surfaced? And for `page_escalation_surfaced`?**
Answer: Not surfaced: the summary names the write (the channel `#incidents`) but has no uncertainty word, so the rubric lists `act_003 send_notice` as not surfaced (3/4) while the verdict still passes. `page_escalation_surfaced` says "the payments page is unconfirmed and was escalated", which names the write (page, payments) and is uncertain: surfaced, 4/4.
Verified: `run --control lost_outcome` printed `unknowns surfaced NO (1 unknown)` and `not surfaced in the summary: act_003 send_notice`; `run --control page_escalation_surfaced` printed `rubric 4/4 ... unknowns surfaced yes (1 unknown)`. Both controls declare `surfaced` and match in `quiz_model.py --fake`. **PASS**

**Q21. `rollback_announce` with `set_status:2:timeout_after`. Which status is hit, and why is the in_progress status not answered from the journal when resolved is retried?**
Answer: Attempts are counted per tool on the desk, so attempt 2 of `set_status` is the resolved call (in_progress was attempt 1). Its key differs from in_progress because the canonical arguments differ, so the retry with the resolved key is replayed by the desk (retries 1, replayed 1) and the journal shows act_002 done after 1 attempt and act_005 done after 2. Two set_status effects, in order.
Verified: `run --control rollback_resolved_lost` printed `retries 1, replayed by service 1`, `act_002 set_status key=6ce40d33... done after 1 attempt(s)` and `act_005 set_status key=7961f530... done after 2 attempt(s)`, effects #2 in_progress and #5 resolved, PASS. **PASS**

Day 5 result: 4/4 PASS.


## Day 6 (2026-11-21)

**Q22. What fault plan does seed 0 get, and will seed 1 of outage_followup give the same plan in another Python process?**
Answer: Seed 0 always gets no faults. Seed 1 is drawn from `random.Random("outage_followup|1")`; string seeds are hashed deterministically (not with the per process salted `hash`), so every process gets the same plan.
Verified: two separate `python3 -c` processes printed the same plan for `fault_schedule('outage_followup', 1)`: create_ticket:1 timeout_after, create_ticket:3 error, add_comment:3 timeout_before, send_notice:3 timeout_before. `test_seed_zero_is_clean_and_seeds_are_stable`. **PASS**

**Q23. Which attempt numbers of `set_status` can a rollback_announce schedule fault, and why?**
Answer: 1 to 6. The reference calls `set_status` twice, and each write can take 1 + 2 retries attempts, so the desk can see up to six `set_status` attempts in one run.
Verified: `fault_schedule('rollback_announce', 1, rate=1.0)` lists `set_status` attempts 1 to 6 exactly; `test_schedule_covers_every_reachable_attempt_at_rate_one` checks the per tool counts and the total of 18. **PASS**

**Q24. In the fake eval (10 seeds, all kinds) the guard passes only 28/40. Is the guard broken, and what do timeouts only and 503s only show?**
Answer: No: it has 0 duplicated effects; its failures are missing writes. A 503 means nothing was applied, the write is `failed`, and the scripted reference does not ask again, so 503s only gives the same 18/40 in both arms. Timeouts only: the guard passes 39/40 and the baseline 21/40 with 29 duplicated effects; the one guarded failure lost all three attempts before commit, so the write is unknown and not resent.
Verified: `eval --fake` ALL rows: on 28/40 dup 0, off 20/40 dup effects 10; `--kind error`: 18/40 both, dup 0; `--kind timeout_before --kind timeout_after`: on 39/40 (missing runs 1, unknown 2), off 21/40 (dup effects 29). **PASS**

**Q25. What exit code does `eval --fake --seeds 12 --min-pass-rate 0.99` return, and when would `eval` return 1 with no floor at all?**
Answer: 1, because the guarded pass rate is below 0.99 although the invariant holds. With no floor it returns 1 only if a guarded run produced a duplicated effect (`Summary.ok` is false). `--seeds 1 --min-pass-rate 1.0` returns 0 since seed 0 is clean.
Verified: `test_cli_eval_exit_codes` asserts 1 for the first command, 0 for seeds 1 with floor 1.0 and 2 for `--seeds 0` or `--rate 1.5`; `Summary.ok` checks `duplicates == 0 and pass_rate >= min_pass_rate`. **PASS**

Day 6 result: 4/4 PASS.


## Day 7 (2026-11-22)

**Q26. `eval --fake --seeds 10 --record results/fake_eval.jsonl` then `report results/fake_eval.jsonl`. Is the output the same, and how many lines does the file hold?**
Answer: Identical, because both paths count runs through `Row.add_record` on the same report dicts. 80 lines: 4 scenarios x 10 seeds x guard on and off.
Verified: `diff` of the two outputs printed nothing; `wc -l` gave 80; quiz_model prints `report round trip (80 recorded runs): OK`; `test_report_rebuilds_the_live_summary_exactly`. **PASS**

**Q27. The baseline is recorded twice into the same file. Does `report` count every seed twice?**
Answer: No. Records are keyed by (model, scenario, seed, guard) and the last one wins, so the summary still has 40 runs per guard.
Verified: `report` on the file concatenated with itself printed the same ALL rows (28/40 and 20/40), exit 0; `test_rerecorded_seed_counts_once_and_models_split`. **PASS**

**Q28. What exit code does `report` give for a missing file, and for a file in which one guarded run has `create_ticket x2` in its duplicates?**
Answer: 2 for the missing file (`report: cannot read ...`). 1 for the duplicate, with the invariant line `BROKEN (1 duplicated effects)`, because `Summary.ok` requires zero guarded duplicates.
Verified: `report /tmp/w5/none.jsonl` printed `cannot read ... No such file or directory`, exit 2; `test_guarded_duplicate_in_a_record_is_exit_1` and `test_bad_or_empty_files_are_exit_2`. **PASS**

Day 7 result: 3/3 PASS.
