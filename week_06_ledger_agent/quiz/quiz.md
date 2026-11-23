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
