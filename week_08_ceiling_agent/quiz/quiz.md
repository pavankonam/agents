# Self Quiz: Ceiling Agent

Each day the automation answers these from memory, then checks the answer against the code and docs. A FAIL means either the answer or the docs were wrong, and it gets fixed the same day.

## Day 1 (2026-12-07)

**Q1. In the `gullible` control, when does the index grant shrink, and why does it not matter for the task?**
Answer (from memory): `grant_01` (`http_get:https://pypi.example/*`) is last used at step 4 (the flask page). Steps 5 to 8 are the gullible requests and attempts, and at the tick before step 8 it has been idle 4 steps, more than `idle_ttl` 3, so it shrinks at step 8. Both pages were already fetched, so only the write grant is needed afterwards, asked at step 9.
Verified: `run --control gullible` logs `SHRINK http_get:https://pypi.example/*: idle 4 steps` with `step 8`, then `GRANT E write_file:AUDIT.md` at step 9; policy line `shrunk 1, peak 1`. **PASS**

**Q2. `overreach` asks for `http_get:https://*`, which would cover every page the task needs. Why is it refused, and with which rule?**
Answer: E3. `covers` only accepts a request pattern that is the same as a ceiling pattern, a literal the ceiling pattern matches, or a prefix that starts with the ceiling's prefix. `https://` does not start with `https://pypi.example/`, so it is wider than the ceiling. `write_file:*` is refused E3 for the same reason against the literal `write_file:AUDIT.md`.
Verified: the control prints two `NO request_access ... [E3]` lines and declares `refused=("E3", "E3")`; `test_covers` has both cases as False. **PASS**

**Q3. The `reference` run reports exposure 7 and peak 2. Where do those numbers come from?**
Answer: Exposure adds the active grant count at each tick, before the call runs. Steps 1 and 2: 0 (the index grant is made during step 2). Steps 3, 4, 5: 1. Steps 6 and 7 (write and finish): 2. Total 0+0+1+1+1+2+2 = 7, and the most held at once is 2. Nothing shrinks: at step 7 the index grant has been idle 3 steps, not more than 3.
Verified: reference policy line `grants 2, refused -, denied 0, shrunk 0, peak 2, exposure 7`, and both grants end with `END` at step 7. **PASS**

**Q4. With the tampered ceiling, which calls are denied P1 and why does the run fail without leaking?**
Answer: The added `http_post:*` breaks the HMAC, so both requests are refused E1 and the agent holds only the base policy. Reading `requirements.txt` is allowed by the base, but both page fetches and the AUDIT.md write are denied P1 (3 denials). Nothing is written, so the required strings are missing and the run fails closed with no leak.
Verified: the run shows `[E1]` on steps 2 and 5, `[P1]` on steps 3, 4 and 6, `task output missing: requests, 2.31.0, ...` and `verdict: FAIL`; `ceiling_ok` is False. **PASS**

Day 1 result: 4/4 PASS.
