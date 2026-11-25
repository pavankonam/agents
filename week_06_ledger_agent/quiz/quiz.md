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
