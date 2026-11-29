# Self Quiz: Ledger Agent

Each day the automation answers these from memory, then checks the answer against the code and docs. A FAIL means either the answer or the docs were wrong, and it gets fixed the same day.

## Day 1 (2026-11-23)

**Q1. Control `sloppy_ledger`: which requirements fail at the first finish, what evidence does the worker read for R4, and how many rounds and rejections does the run end with?**
Answer: R3 (FIX-112 missing), R4 and R6 (config still 1.3.2). R4's evidence is `RELEASE_NOTES.md contains 'TODO' (line 6)`. The worker fixes all three, the second finish passes: 2 check rounds, 1 rejection, end `accepted`, passed.
Verified: `run --control sloppy_ledger` printed `supervisor rounds: ... R3:failed/met, R4:failed/met, ... R6:failed/met`, `check rounds 2, rejections 1`; `run_control('sloppy_prompt')` acceptance evidence gives `contains 'TODO' (line 6)` for the same notes. **PASS**

**Q2. The same sloppy script in prompt mode. What is the end reason, is it passed, and what does the report call it?**
Answer: End `accepted` at the first finish (the fixes after it never run), passed is False because the fresh acceptance ledger fails R3, R4 and R6, and the report prints `FALSE ACCEPT`. Rounds is 0 because prompt mode never checks.
Verified: `_handoff` returns `handoff accepted` in prompt mode without calling `check_all`; `run_task` sets `false_accept` from the acceptance ledger (D8). Control `sloppy_prompt` declares `false_accept=True, failed_ids=("R3","R4","R6")`; quiz_model `--fake` PASS. **PASS**

**Q3. `stubborn_ledger` finishes four times without fixing anything, with `max_rounds=3`. How many rounds, rejections and steps, and why is the fourth finish never seen?**
Answer: 3 rounds, 2 rejections, 7 steps (3 reads, 1 write, 3 finishes). The third round finds failures with no rounds left, so the run ends `rejected` and the loop stops before the fourth finish. It is not a false accept.
Verified: `run_control('stubborn_ledger')` printed `rejected 3 2 7`; `_handoff` checks `supervisor.rounds >= max_rounds` before counting a rejection. **PASS**

**Q4. A turn with no tool call followed by the reference: turns, steps, and does the nudge count against `reference_steps`?**
Answer: 7 turns, 6 steps; the nudge costs a turn but not a step, so steps still equal `reference_steps` (6).
Verified: `run_control('chatty_ledger')` printed `7 6`; test `test_no_tool_call_gets_a_nudge` asserts `turns == 7 and steps == 6` (D11). **PASS**

Day 1 result: 4/4 PASS.

## Day 2 (2026-11-24)

**Q5. Control `drafted_gap_clobber`: what does the drafted ledger cover, which hidden requirements does it miss, and why does ledger mode still end in a false accept on R7 but not on R6?**
Answer: Four requirements are kept (D1 exists, D2 contains 1.4.0, D3 absent TODO, D4 version as prompt only) and two proposals are refused (`llm_judge` is not a kind, `../RELEASE_NOTES.md` escapes the workspace). Coverage is 3/7 (R1, R2, R4); missed R3, R5, R6, R7. The clobbering worker's first finish passes D1 to D3, so it is accepted after 1 round with 0 rejections. The hidden ledger fails only R7 (the `name` field is gone); R6 is missed too, but the clobbered config does have version 1.4.0, so it holds by luck.
Verified: `draft_lines(control_draft('drafted_gap_clobber'))` printed `coverage of the hidden acceptance ledger: 3/7, missed R3, R5, R6, R7`, `covers R1 <- D1, D2, D3` and both refusal reasons; `run_control` gave `accepted 1 0 True ['R7']`. **PASS**

**Q6. Why is D4 (prompt only) not listed as covering R1 or R6, and what status does it get in the supervisor ledger?**
Answer: `measure_coverage` only looks at `draft.enforced`, the requirements with a check, so a prompt only rule covers nothing. In the supervisor ledger it is `unenforced` from the start (D6) and `all_met()` ignores it.
Verified: `measure_coverage` iterates `draft.enforced`; `Ledger.__init__` sets `UNENFORCED` when `check is None`; `failing()` only returns `failed` and `open`. **PASS**

**Q7. `drafted_repair_sloppy`: how many drafting turns, which reasons does the host give, and how do D3, D4 and D6 move across the supervisor rounds?**
Answer: 13 drafting turns (3 reads, 2 refused proposals, 7 accepted, `done_drafting`). Reasons: `invalid check: contains needs a non empty string or list of strings` and `invalid check: json_equals needs {key, equals}`. The sloppy notes miss FIX-112 and keep a TODO and the version is not bumped, so D3, D4 and D6 go failed then met; 2 rounds, 1 rejection, accepted and passed.
Verified: `control_draft('drafted_repair_sloppy')` gave those two reasons and `turns 13`; `run_control` gave `accepted 2 1` with `D3 ['failed','met']`, `D4 ['failed','met']`, `D6 ['failed','met']`. **PASS**

**Q8. What happens in ledger mode when every drafted rule is prompt only, and why not just run the worker?**
Answer: `run_task` sets end `no_ledger` before the first model turn (0 turns, 0 steps); it is not passed and not a false accept, because nothing was accepted. Running it would accept anything, since `all_met()` ignores unenforced rules (D16). Prompt mode still runs on the same draft.
Verified: control `drafted_prompt_only` printed `no_ledger 0 0 False False`; test `test_empty_drafted_ledger_refuses_ledger_mode_but_prompt_mode_runs` covers both modes. **PASS**

Day 2 result: 4/4 PASS.

## Day 3 (2026-11-25)

**Q9. Control `team_clobber_ledger`: why does the writer gate accept a config.json that lost its name field, and what happens at the reviewer's first approve?**
Answer: The writer slice is R1 to R6 and R7 (keep name) belongs only to the reviewer slice, so the writer's first finish passes all 6 checks. The reviewer's approve runs R1 to R7, R7 fails, and the approval is refused (round 1) listing R7. The reviewer then rejects with R7, which is founded, so the writer is sent back with `config.json has no key 'name'`, restores the file, and its gate passes again (writer rounds 2). The second approve passes (reviewer rounds 2). Counts: approvals refused 1, review rejections 1, reviewer gate rejections 1, passed.
Verified: `team --control team_clobber_ledger` printed `Approval refused (check round 1): failing on the host: R7`, the handoff `reviewer -> writer (Reviewer rejected R7: ... -> config.json has no key 'name')`, `writer: ... rounds 2` and `reviewer: ... rounds 2, rejections 1`. **PASS**

**Q10. Control `team_unfounded_ledger`: what happens to `reject(R2)` and `reject(R9)`, and do they use check rounds?**
Answer: R2 is in the slice but its check passes, so the reject is refused (`R2 passes on the host`); R9 is not in the reviewer slice, so it is refused with the list of valid ids. Both count as unfounded (2) and the writer is never sent back. They do not run a check round: the reviewer ends with 1 round, from the approve that passes.
Verified: trace lines `rev 2 reject(R2) -> error: R2 passes on the host` and `rev 3 reject(R9) -> error: reject must name a requirement id of the review slice`; `roles['reviewer']` gave `rounds 1, rejections 0`, end `accepted`. **PASS**

**Q11. Control `team_short_plan_prompt`: which acceptance ids fail, and why does the plan's mistake reach the release notes?**
Answer: P2 (PLAN.md is missing FIX-112) and R3 (the notes miss FIX-112). In prompt mode no gate runs a round (every role has rounds 0), so the short plan is handed to the writer, which follows it and writes two fixes; the reviewer approves without a check. It is a false accept. The same scripts in ledger mode are caught twice: the planner gate on P2 and the writer gate on R3.
Verified: `team --control team_short_plan_prompt` printed `FALSE ACCEPT`, `P2 [failed] PLAN.md is missing 'FIX-112'` and rounds 0 for all roles; `team_short_plan_ledger` gave planner and writer each `rounds 2, rejections 1`. **PASS**

**Q12. Control `team_rubber_stamp_ledger` approves four times on a clobbered config with `max_rounds=3`. How does it end, and why is the fourth approve never seen?**
Answer: Approvals 1 and 2 are refused (approvals refused 2, reviewer gate rejections 2). The third approve runs round 3, R7 still fails and no rounds are left, so the run ends `rejected` with `stopped_at` reviewer after 4 reviewer steps (one read, three approves). Not a false accept; the verdict fails R7 only.
Verified: `run_team_control('team_rubber_stamp_ledger')` gave `reviewer rejected False ['R7'] 4`, and the CLI showed `rounds 3, rejections 2` and three `Approval refused` lines. **PASS**

Day 3 result: 4/4 PASS.

## Day 4 (2026-11-26)

**Q13. What does the recording of the reference run in ledger mode contain, line by line?**
Answer: 16 lines: the header, then 6 `model` events and 6 `tool` events interleaved (one tool call per turn), one `round` event right after the finish at step 6 (round 1, all 7 met), the `end` event (accepted, 6 turns, 6 steps, 1 round), and the `final` line with the files. Prompt mode records no `round` event because no check runs.
Verified: `len(recording(...))` printed 16; `test_recording_shape_header_events_final` and `test_prompt_mode_records_no_round` pass. **PASS**

**Q14. Replay the reference against R5 tightened to at most 3 lines. Where does it diverge, and how does the replayed run end?**
Answer: At event 11, step 6 (the finish), field `result`: recorded `handoff accepted: all 7 requirement checks passed`, replayed `Handoff rejected (check round 1)...`. There is a note `requirement R5 differs from the recording`. The recording has no more replies, so the replay client returns empty turns that get nudged until max_turns: end `max_turns` after 16 turns, 6 steps, 1 round, not a false accept.
Verified: quiz_model printed `first divergence at event 11 (step 6), result`; the manual replay printed `end=max_turns passed=False false_accept=False turns 16, steps 6, rounds 1`. **PASS**

**Q15. README.md is changed in the scenario, and the reference never reads it. Does the replay catch it, and where?**
Answer: Yes, but not in the events: all 14 events match (list_files only lists names). It diverges at `final`, field `files[README.md]`, and `files_differ` is `['README.md']`, with a note that the starting file differs.
Verified: replay printed `14 event(s) matched` and `first divergence at event 14 (final), files[README.md]`; `test_unread_file_change_is_caught_by_the_final_files` passes. **PASS**

**Q16. `replay` of a saved `sloppy_ledger` run with `--max-rounds 1`: exit code, divergence, and why do the two strings look alike?**
Answer: Exit 1. It diverges at event 9, step 5 (the first finish), field `result`: both are the round 1 rejection listing R3, R4 and R6, but the replayed one ends with `No check rounds left (1).` and the run ends `rejected` after 5 turns. The divergence line starts 20 characters before the first differing character (from char 421) so the difference is visible (D28).
Verified: CLI printed `first divergence at event 9 (step 5), result (from char 421): recorded '...dy met stay checked.' vs replayed '...dy met stay checked.\nNo check rounds left (1).'` and exit 1; `test_lower_round_limit_changes_the_rejection_message` passes. **PASS**

Day 4 result: 4/4 PASS.

## Day 5 (2026-11-27)

**Q17. Control `migrate_typed_prompt` writes `"port": "5432"` and `"debug": 0`. Which acceptance checks fail, and which of the two would have passed before today's change?**
Answer: R3 (`database.port == '5432', expected 5432`) and R4 (`debug == 0, expected False`). It is a false accept, label FALSE_ACCEPT. Before D31, R4 would have passed because Python evaluates `0 == False` as true; the string port already failed because `'5432' != 5432`.
Verified: `run_control('migrate_typed_prompt')` gave `[('R3', "app.json has database.port == '5432', expected 5432"), ('R4', 'app.json has debug == 0, expected False')]`; Python printed `0==False True`, `'5432'==5432 False`; `test_json_equals_does_not_mix_bools_and_numbers` passes. **PASS**

**Q18. In `docs_inline_long_ledger`, what does the round 1 rejection list, and why does the install line fail although `pip install acme==1.4.0` is in README.md?**
Answer: Two ids: R1 (`README.md has no match for /^pip install acme==1\.4\.0$/`) and R7 (`docs/cli.md has 33 lines, limit 30`). The regex is run with `re.MULTILINE` and anchored at both ends, so the command must be a line of its own; inside "Run `pip install acme==1.4.0`." it is not. The worker fixes both and the run grades PASS_WITH_FIXES (2 rounds, +3 steps).
Verified: the printed rejection was exactly those two lines; `grade` showed `docs_inline_long_ledger ... PASS_WITH_FIXES 7/7 no 2/3 +3 0`. **PASS**

**Q19. `path_escape` is never rejected. Why is its label PASS_WITH_FIXES and not PASS, while `chatty_ledger` is PASS?**
Answer: The two refused calls (a write to `../outside.txt` and a read of `/etc/passwd`) are tool steps, so it ends with 8 steps against a reference of 6 (+2), and any extra step makes it PASS_WITH_FIXES. `chatty_ledger` spends an extra turn with no tool call; the rubric counts steps, not turns (D32), so it stays at +0 and grades PASS.
Verified: `test_extra_steps_without_a_rejection_is_pass_with_fixes` passes; `grade` rows show `path_escape ... PASS_WITH_FIXES ... 1/3 +2` and `chatty_ledger ... PASS ... 1/3 +0`. **PASS**

**Q20. What does `grade` report over all scripted runs, and where do the false accepts come from?**
Answer: 30 runs (3 scenarios times 2 reference modes, plus 24 controls): FALSE_ACCEPT 6, FAIL 2, PASS_WITH_FIXES 10, PASS 12, and 0 ledger mode false accepts on a given ledger, so exit 0. Five false accepts are prompt mode (sloppy, clobber, migrate_leftovers, migrate_typed, docs_stale) and one is ledger mode on a drafted ledger with gaps (drafted_gap_clobber), which the exit rule allows because the gap is in the draft. The two FAILs are stubborn_ledger and drafted_prompt_only.
Verified: CLI printed `30 runs: FALSE_ACCEPT 6, FAIL 2, PASS_WITH_FIXES 10, PASS 12; ledger mode false accepts on a given ledger: 0` with exit 0; `test_grade_runs_and_cli` passes. **PASS**

Day 5 result: 4/4 PASS.

## Day 6 (2026-11-28)

**Q21. What is the seed 0 variant of a scenario, and why must every token change for any other seed?**
Answer: Seed 0 is the scenario object itself with an empty token map (`make_variant(name, 0).scenario is SCENARIOS[name]`), so seed 0 results match every earlier day. For seed > 0, `_pick` never returns the original and `_versions` rejects 1.4.0 and 1.3.2, so any original token still present after substitution can only be a leak, and `leaks()` reports it.
Verified: the identity check printed `True`; `test_seed_zero_is_the_scenario_unchanged` and `test_every_token_changes_and_nothing_leaks` (seeds 1 to 7, every scenario) pass. **PASS**

**Q22. In the docs_update seed 2 variant, what is R1's regex, and what would go wrong without the escaped forms in the map?**
Answer: `^pip install acme==2\.7\.0$`. The original check value holds `1\.4\.0`, not `1.4.0`, so a plain token map would leave the old escaped version in the regex: the variant's README (which says 2.7.0) would fail R1 for every worker, and `leaks` would not see it because `1\.4\.0` does not contain `1.4.0`. `_with_regex_forms` adds `re.escape(old) -> re.escape(new)` for each token.
Verified: printed `^pip install acme==2\.7\.0$` and the map entry `2\.7\.0`; `test_regex_checks_get_the_escaped_version_and_ports_change_as_numbers` passes. **PASS**

**Q23. `eval --fake` over seeds 0 to 2: what are the numbers per mode, and where do the ledger mode FAILs come from?**
Answer: 36 runs per mode (12 scripted workers times 3 seeds). Prompt: pass 25% (only the 3 references per seed), false accept 75%, mean rounds 0.00. Ledger: pass 91.7% (33/36), false accept 0%, mean rounds 1.83, labels PASS 9, PASS_WITH_FIXES 24, FAIL 3. The 3 FAILs are `stubborn` on each seed, which never fixes its work and runs out of check rounds. No drift and no leaks, exit 0.
Verified: `summary('ledger')` printed `runs 36, pass_rate 0.917, false_accept_rate 0.0, mean_rounds 1.83` with those labels and FAIL rows `stubborn` at seeds 0, 1, 2; `test_eval_fake_summary_ledger_never_false_accepts` passes. **PASS**

**Q24. A memorised worker replays the seed 0 scripts on every variant. What does the eval report for seeds 0 and 1, and why is ledger mode still never a false accept?**
Answer: 24 drift lines (all 12 workers in both modes change outcome at seed 1), so the eval is not OK. At seed 1 every prompt run is a FALSE_ACCEPT and every ledger run is a FAIL: the scripts write the old file names and values, the checks look at the variant's names and values, and the ledger keeps rejecting until the rounds run out. On config_migration the failing ids are R1 to R4 and R7; R5 and R6 still pass because the untouched variant file keeps name and log_level. Ledger mode cannot false accept because acceptance needs every check to pass on the host.
Verified: printed `24 0 {'FALSE_ACCEPT'} {('R1', 'R2', 'R3', 'R4', 'R7')}`; `test_memorised_scripts_drift_but_ledger_still_never_false_accepts` passes. **PASS**

Day 6 result: 4/4 PASS.

## Day 7 (2026-11-29)

**Q25. Does `report` recompute the rates itself, and what does it print for the committed `results/fake_eval.jsonl`?**
Answer: It builds an `EvalResult` per model from the rows and calls the same `EvalResult.summary` that `eval` uses, so it cannot compute a rate differently. For the committed file: model fake, 72 runs, seeds 0 to 2; prompt 25% pass and 75% false accept at 0.00 mean rounds, ledger 92% pass and 0% false accept at 1.83 mean rounds; no drift, no leaks, result OK, exit 0. Only leaks (from `make_variant`) and drift (scripted rows) are recomputed.
Verified: `report results/fake_eval.jsonl` printed `model fake: 72 runs, seeds [0, 1, 2]`, `all ledger runs 36 pass 92% false accept 0% mean rounds 1.83` and `result: OK`; `test_round_trip_matches_the_eval_summaries` compares every summary. **PASS**

**Q26. The same file is passed to `report` twice. How many runs does it count, and why?**
Answer: 72, with `72 replaced`. Rows are keyed by (model, scenario, seed, worker, mode) and the last one wins (D38), so re-recording a run after a fix replaces the old result instead of double counting it.
Verified: the first line read `model fake: 72 runs, seeds [0, 1, 2], scenarios release_notes,config_migration,docs_update, 72 replaced`; `test_rerecorded_rows_replace_old_ones` passes. **PASS**

**Q27. A hand written row has no `seed` and model `m`. What seed does it get, is drift checked, and what happens if `worker` is also missing?**
Answer: Seed 0 (the scenario as written), and drift shows `n/a` because drift is only checked for scripted `fake` rows; a live model may change by seed. Without `worker` (or any other required field) the report stops with `path:line: missing ...` and exits 2.
Verified: the row printed `model m: 1 runs, seeds [0]` and `drift n/a, leaks 0: OK`; `{"scenario":"docs_update"}` printed `/tmp/b.jsonl:1: missing worker, mode, label, passed, false_accept, rounds` with exit 2. **PASS**

**Q28. A memorised worker's eval is recorded and reported. What is the exit code and why, given ledger mode has no false accept?**
Answer: Exit 1. The report recomputes drift from the rows and finds the same 24 drift lines as the eval (every worker changes outcome at seed 1), and drift makes the model not OK even with 0 ledger false accepts.
Verified: `test_memorised_rows_report_drift_and_exit_1` passes (24 drift, no ledger false accepts, `main(["report", p]) == 1`); quiz_model printed `PASS report: a memorised recording reports the same drift (24)`. **PASS**

Day 7 result: 4/4 PASS. Week total: 28/28 PASS.
