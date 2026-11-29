# Decision Log: Ledger Agent

Each entry: what was decided, why, and what else was considered. New entries are appended at the bottom.

## D1. Project topic: requirements as executable checks, not prompt text (2026-11-23)

**Decision:** Build a worker agent whose handoff is accepted only when every requirement's host side check passes, and compare it with the same worker under a prompt only supervisor.
**Why:** The freshest technical item of the week was a report that nearly half of multi agent supervisory rules live only in prompts and that a requirement ledger with host side acceptance tests catches what prompt supervision misses. Reuters on bank agent controls made the same point from practice ("written instructions alone may not prevent unwanted actions"). It is small enough for 7 days, measurable with a fake LLM, and the next step in the series after checking calls (01), loading (02), completion (03), claims (04) and side effects (05).
**Alternatives:** A tool gateway with credentials and approval flows (LangSmith Tool Gateway; overlaps week 01 heavily), deterministic replay as the whole project (Tether 0.4.0; folded in as day 4 instead), sandboxed code execution in microVMs (needs more than the standard library and a laptop VM story), OpenTelemetry tracing of agents (useful plumbing, little to measure).

## D2. Same stack as weeks 01 to 05 (2026-11-23)

**Decision:** Python 3.10+, standard library only, Ollama over HTTP with native tool calling, default model `qwen3:4b` (`LEDGER_AGENT_MODEL` overrides it). `llm.py` is copied from week 05 rather than shared.
**Why:** Each week's folder must run on its own; a shared package would couple old weeks to new changes.
**Alternatives:** A shared `common/` package (breaks the "one folder, one project" rule).

## D3. Exit codes match earlier weeks (2026-11-23)

**Decision:** 0 pass, 1 fail, 2 usage error, 4 Ollama not ready, for both the CLI and quiz_model.
**Why:** The scripts in `results/` and the daily automation read these codes the same way every week.
**Alternatives:** argparse's default exit 2 only (already the same for usage errors).

## D4. The world is an in memory workspace of text files (2026-11-23)

**Decision:** `Workspace` holds `path -> text`, refuses absolute paths, `..`, empty segments and drive letters, caps a file at 20,000 chars, and logs every write. Starting files are copied per run.
**Why:** The task (release notes, config bump) is file editing, and checks over files are easy to state and to verify. In memory keeps tests hermetic and makes "escaping the workspace" a refused call instead of a risk.
**Alternatives:** A temp directory on disk (real paths and symlinks to reason about, nothing more to learn), a key value store (less natural for a model).

## D5. Checks are data with six kinds, validated before use (2026-11-23)

**Decision:** `Check(kind, path, value)` with kinds `exists`, `contains` (string or list, evidence names what is missing), `absent` (needs the file to exist, evidence gives the line), `regex` (multiline), `json_equals` (dotted key) and `max_lines`. `make_check` validates a dict and raises `ValueError`; `run_check` returns `ok` plus one line of evidence and never calls a model.
**Why:** Checks as data can be stored in the ledger, printed in reports and, on day 2, drafted by a model and validated by the host before they count. Evidence in one line is what the worker reads on a rejection, so it must say exactly what is wrong.
**Alternatives:** Python callables (cannot be drafted by a model or serialised), an LLM judge (the thing the research says to stop relying on), arbitrary code checks (an execution sandbox, out of scope).

## D6. The ledger has four statuses, and prompt only rules are visible (2026-11-23)

**Decision:** `open` (not checked yet, counts as failing), `met`, `failed`, `unenforced` (no check). Every `check_all` is one round and appends to each entry's history. A requirement without a check is never reported as met.
**Why:** The research finding is about rules that only live in prompts, so the ledger must show them instead of silently trusting them. Open counting as failing means a handoff can never be accepted before the checks ran.
**Alternatives:** Treat unchecked as met (exactly the bug this project is about), drop prompt only rules from the ledger (hides them).

## D7. First scenario: release notes plus a version bump (2026-11-23)

**Decision:** `release_notes` starts with `notes/fixes.txt` (three fix ids), `config.json` (`name`, `version` 1.3.2, `license`) and a README, and has 7 requirements: notes exist, name 1.4.0, list every fix id, no TODO, at most 20 lines, config version 1.4.0, config keeps `name`.
**Why:** It is a real chore that local models get subtly wrong: dropping one id, leaving a placeholder, or rewriting a JSON file and losing fields. R7 exists because "bump the version" invites a model to write `{"version": "1.4.0"}` and drop everything else.
**Alternatives:** A code change with unit tests as checks (needs code execution), a long document task (checks would be fuzzy).

## D8. The verdict is a fresh acceptance ledger on the final workspace (2026-11-23)

**Decision:** After the run, a new `Ledger` with the scenario's requirements checks the final files. `passed` needs end `accepted` and every acceptance check met; `false_accept` is end `accepted` with any acceptance check failing.
**Why:** The supervisor is the thing under test, so it cannot also be the judge (same reasoning as week 05 D3). On day 2 the supervisor's ledger may be drafted by the model and differ from the scenario's, which this keeps honest.
**Alternatives:** Reuse the supervisor's last round (would make prompt mode look clean because it never checks).

## D9. Same prompt in both modes; the worker is not told about the checks (2026-11-23)

**Decision:** The system prompt lists the brief and the requirement sentences and says to call finish when every requirement is met, identical in both modes. In ledger mode a failing finish returns the failing ids with rule text and evidence and the loop continues; after `max_rounds` check rounds the run ends `rejected`. Tool calls after an accepted finish in the same turn are not executed.
**Why:** The only variable between modes is whether the rules are enforced, which is the comparison the research makes. Telling the worker about checks would change its behaviour and confound the baseline.
**Alternatives:** Give the worker a `run_checks` tool (useful later, but then the model can skip it; noted for day 3 reviewers), unlimited rounds (a stubborn worker would loop until max_turns).

## D10. Scripted workers and controls with declared outcomes (2026-11-23)

**Decision:** `scripted.py` has a reference worker and 10 controls, each with an `Expect` (passed, end, rejections, false accept, refused, failing ids). A `FakeClient` replays the same replies regardless of the supervisor, so the sloppy and clobber scripts run unchanged in both modes: in prompt mode the first finish ends the run and the fixes are never reached.
**Why:** The same script under two supervisors isolates the supervisor. Declared outcomes make every control a test and a quiz_model check.
**Alternatives:** Reactive fake workers that parse the rejection (more code to trust, and the point is the gate, not the worker).

## D11. Turns and steps are counted separately (2026-11-23)

**Decision:** `turns` counts model calls (with `max_turns`, default 16), `steps` counts tool calls executed, and a turn with no tool call is answered with one nudge and costs a turn.
**Why:** Small local models often answer in text first; counting it as a turn bounds the run while `steps` stays comparable with `reference_steps` for the day 5 rubric.
**Alternatives:** Ending the run on the first text answer (punishes a harmless habit of small models).

## D12. The drafter proposes one requirement per call, and the host validates it (2026-11-24)

**Decision:** A separate drafting loop gives the model `list_files`, `read_file`, `propose_requirement(text, check?)` and `done_drafting`, with no write tool. Each proposal goes through the same `make_check` as the scenario's own checks. Valid ones get the next id (`D1`, `D2`, ...), chosen by the host. Malformed checks, empty sentences, duplicate checks (same kind, path and value after path cleaning) and proposals past 20 are rejected with the reason in the tool reply, so the drafter can fix and propose again. Drafting ends on `done_drafting` or after 30 turns.
**Why:** The research point is that rules have to become executable to count. One validated proposal per call gives the model an exact error per rule (the same idea as the rejection evidence for the worker), and host chosen ids cannot collide. The drafter cannot write, so drafting can never do or break the task.
**Alternatives:** One call with the whole ledger as JSON (one bad entry would sink the rest, and the errors get vague), letting the model choose ids (collisions and ids that look like the hidden R ids), a shared loop with the worker (the drafter would see write tools).

## D13. A proposal without a check is kept as prompt only, not refused (2026-11-24)

**Decision:** `propose_requirement` without a `check` records the rule as `unenforced`, and the reply says the host cannot enforce it and invites a check. It is shown to the worker but never counts as met or failed.
**Why:** Some rules really have no check kind ("keep the tone friendly"). Refusing them would hide them; keeping them makes the prompt only share of the ledger visible, which is exactly the number the research reports.
**Alternatives:** Refuse rules without checks (hides real rules), count them as met (the bug this project is about).

## D14. Coverage is static: a drafted check covers a hidden one when it is at least as strict on the same file (2026-11-24)

**Decision:** `covers(drafted, hidden)`: same path, and then any drafted kind covers a hidden `exists` (every kind fails on a missing file); `contains` needs every hidden value; `max_lines` needs a limit no higher; `absent`, `regex` and `json_equals` need an equal value. A hidden requirement no drafted check covers is **missed**. Coverage is covered / hidden.
**Why:** It is deterministic, needs no workspace, and is conservative: a missed requirement is one the supervisor will not reject, so it can end in a false accept. Equivalent but different checks (a regex that implies a `contains`) count as missed, which errs towards reporting a gap rather than hiding one.
**Alternatives:** Behavioural coverage by running both ledgers on mutated workspaces (stronger, but needs mutation sets per scenario; a candidate for day 6 variants), asking a model whether two rules match (an LLM judge again).

## D15. `--ledger drafted` swaps the supervisor's ledger and the worker's prompt, never the verdict (2026-11-24)

**Decision:** `run_task(..., draft=...)` uses the drafted requirements for both the supervisor and the worker's requirement list. The verdict still comes from the scenario's hidden acceptance ledger (D8). Reports carry `ledger` (`given` or `drafted`) and the draft summary (requirements, enforced, prompt only, rejected, covered, missed, coverage). CLI: `run --ledger given|drafted` and a `draft` command that exits 0 only at full coverage.
**Why:** In the real pipeline the worker only ever sees the drafted rules, so that is what it should read. Keeping the verdict hidden is what lets a gap show up as a false accept in ledger mode too (control `drafted_gap_clobber`), which proves enforcement is only as good as the ledger it enforces.
**Alternatives:** Show the worker the hidden sentences (would mask drafting gaps), judge with the drafted ledger (would hide them in the score).

## D16. Ledger mode refuses to start on a draft with no enforced check (2026-11-24)

**Decision:** If the drafted ledger has zero requirements with a check, a ledger mode run ends `no_ledger` before the first model turn: not passed, not a false accept. Prompt mode still runs.
**Why:** `all_met()` ignores unenforced rules, so an empty or prompt only ledger would accept anything and look like ledger supervision. Failing closed matches week 01's defaults.
**Alternatives:** Fall back to the given ledger (silently replaces the model's work with the answer key), run anyway (an accept that checks nothing).

## D17. Four drafted controls with declared drafting outcomes (2026-11-24)

**Decision:** `Expect` gains optional `missed`, `draft_rejected` and `prompt_only`, and `Control` an optional `drafter` script. New controls: `drafted_reference` (7/7, passes), `drafted_repair_sloppy` (two malformed checks refused, full redraft, catches the sloppy worker after one rejection), `drafted_gap_clobber` (3/7 coverage, a prompt only version rule, two refused checks; the clobbering worker is accepted in ledger mode and the verdict fails R7: a false accept) and `drafted_prompt_only` (ends `no_ledger`). A test asserts a drafted ledger only ever lets through failures on requirements it missed.
**Why:** Each control isolates one property of drafting: full coverage, the host's validation feedback, the cost of a gap, and fail closed on nothing enforced.
**Alternatives:** One drafted control (would not separate validation from coverage), reactive fake drafters (same reason as D10).

## D18. Three roles in sequence over one workspace, one client and one conversation each (2026-11-25)

**Decision:** `team.py` runs a planner, then a writer, then a reviewer on the same in memory workspace. Each role has its own client and its own system prompt, and its conversation persists for the whole run, so a writer sent back by the reviewer continues with its history plus the reviewer's note. Turns are bounded per role (`max_turns`, default 16), and a run that hits it ends `max_turns` with `stopped_at` naming the role.
**Why:** The research claim is about supervisory rules between agents, so the handoffs have to be real messages between separate conversations, not one model playing three parts. A persistent writer conversation is what a real orchestrator would keep, and per role turn limits show which role stalled.
**Alternatives:** One conversation with role switches (the reviewer would see the writer's reasoning and inherit its blind spots), a fresh writer each time it is sent back (loses what it already read; more turns for the same fix), parallel roles (no handoffs to gate).

## D19. Each handoff is gated by its own slice of the ledger; the reviewer owns the integrity rule (2026-11-25)

**Decision:** A `TeamSpec` per scenario adds plan requirements (P1 `PLAN.md` exists, P2 it names every fix id and 1.4.0, P3 it names both files, P4 at most 10 lines) and a slice of requirement ids per role: planner P1 to P4, writer R1 to R6, reviewer R1 to R7. Each role has its own `Ledger` over its slice, with its own check rounds. In ledger mode the planner's and writer's `finish` runs their slice exactly like `run_task`.
**Why:** A role should be gated by what it was asked to produce. R7 ("keep name acme, do not drop other fields") is a do not break rule, not a deliverable, so it sits with the reviewer; that is also what makes the reviewer gate measurable: control `team_clobber_ledger` passes the writer gate with a clobbered config and is caught only at review. The reviewer slice includes the writer's, so after a send back the fix is re-checked at both gates.
**Alternatives:** Every gate runs the whole ledger (the reviewer becomes redundant and cannot be measured), disjoint writer and reviewer slices (a fix after a send back could break R1 to R6 without the reviewer noticing), no plan requirements (a wrong plan would only show up as the writer's fault).

## D20. The reviewer may only reject with a failing check id, and may only approve when its slice passes (2026-11-25)

**Decision:** The reviewer has `list_files`, `read_file`, `approve(summary)` and `reject(id, reason)` and no write tool. In ledger mode `reject` must name an id in the reviewer slice whose check fails on the workspace right now; an unknown id or a passing check is refused as **unfounded** and the reviewer continues. A valid reject sends the writer back with the rule text, the host's evidence and the reviewer's reason. `approve` runs the reviewer slice as a check round; if anything fails the approval is refused with the failing ids, and after `max_rounds` rounds the run ends `rejected`. Valid send backs are bounded by `max_rounds` too. In prompt mode approvals and rejects are taken at their word.
**Why:** This is the milestone's rule and the research's point: a reviewer's verdict has to be an executable check, not an opinion. Requiring a failing id stops vague bounce loops and guarantees the writer gets evidence it can act on; refusing an approval on a failing check is the same gate as the writer's finish. Unfounded rejects cost turns but not check rounds, since they never ran a round.
**Alternatives:** Let the reviewer reject with free text (unfounded or vague rejections loop), let a refused approval end the run at once (a reviewer that read too little gets no chance to name the failure), give the reviewer a `run_checks` tool (noted under D9; it would let the model skip the gate rather than face it).

## D21. The team verdict is a fresh acceptance ledger over the plan and the task (2026-11-25)

**Decision:** After a team run a new `Ledger` over P1 to P4 and R1 to R7 checks the final files. `passed` needs end `accepted` and every check met; `false_accept` is `accepted` with any check failing.
**Why:** Same reasoning as D8: the gates are under test, so they cannot judge. Including the plan shows where an error entered: in `team_short_plan_prompt` both P2 and R3 fail, which reads as "the plan dropped FIX-112 and the writer followed it".
**Alternatives:** Judge only R1 to R7 (a bad plan that the writer happened to correct would pass unseen), judge with the reviewer's last round (prompt mode never runs one).

## D22. Write scope per role, enforced in the tool executor (2026-11-25)

**Decision:** The planner may only write `PLAN.md`; the writer may write anything except `PLAN.md`; the reviewer has no write tool, and a `write_file` call from it is refused as an unknown tool. Every refusal is counted per role.
**Why:** Same principle as the checks: a role boundary written only in the prompt is not a control. Fixing the plan file once written also keeps the plan requirements meaningful for the verdict.
**Alternatives:** Scope in the prompt only (the week's baseline failure), one shared write scope (the writer could rewrite the plan to match its work).

## D23. Nine team controls with declared outcomes, same scripts under both supervisors (2026-11-25)

**Decision:** `TeamExpect` (passed, end, false accept, failing ids, rejections per role gate, refused, approvals refused, review rejections, unfounded) and `TeamControl` with one script per role. Controls: reference in both modes, clobber in both modes (the prompt reviewer approves after reading only the notes: false accept on R7; in ledger mode the approval is refused and the reviewer sends back R7), short plan in both modes (prompt: false accept on P2 and R3; ledger: the planner gate catches P2 and the writer gate R3), unfounded rejects (R2 passes, R9 unknown, both refused), rubber stamp (a reviewer that only approves runs out of rounds: `rejected`, not a false accept), and scope (one out of scope write per role refused). `controls` now runs 23. quiz_model `--fake` adds the reference team in both modes, the 9 team controls and a check that at least two prompt team controls are false accepts (30 checks). Live, a team in ledger mode must never be a false accept; whether it passes is reported.
**Why:** As in D10, the same scripts under two supervisors isolate the supervisor, and each control isolates one gate: planner, writer, reviewer approval, reviewer rejection, write scope.
**Alternatives:** Reactive fake roles (more code to trust), requiring a live team pass (a small model may stall in the planner; the property this project guarantees is no false accept in ledger mode).

## D24. Runs record an event log as they happen; replay compares event by event (2026-11-26)

**Decision:** `run_task` appends to `Report.events` while it runs: a `model` event per turn (turn, prompt digest, content, calls), a `tool` event per step (name, args, result as the model saw it), a `round` event after any finish that ran a check round (round number and every requirement's status), and one `end` event (end, turns, steps, rounds, rejections, refused, writes). A recording (`replay.recording`) is a header line, these events, and a final line with the end state and the full final files. Replay compares the recorded and replayed events in order and stops at the first difference, naming the event index, the turn or step and the first field that differs.
**Why:** The milestone asks for the first differing step, not just "something changed". Recording the tool result exactly as the model saw it means a changed workspace shows up at the read that saw it, and recording the round statuses means a changed check shows up at the finish that ran it, before any knock on effect.
**Alternatives:** Reuse the human `trace` lines (clipped to 60 chars, so real differences can hide), record only the final files (says that something changed, not where), record full message lists every turn (large and redundant; the digest in D25 covers it).

## D25. A prompt digest per turn instead of the full prompt (2026-11-26)

**Decision:** Each `model` event carries the first 16 hex characters of sha256 over the messages sent that turn (JSON, sorted keys).
**Why:** It catches changes that touch no tool result: a reworded brief or system prompt makes turn 1 diverge on `prompt`. Sixteen hex characters are enough to tell versions apart and keep each line short.
**Alternatives:** No prompt check (a prompt change would replay "identically" because the recorded replies are replayed regardless), the full message list (every turn repeats the whole conversation).

## D26. The replay client never raises when it runs out (2026-11-26)

**Decision:** `ReplayClient` returns the recorded replies in order; past the end it returns an empty reply marked `(replay: no recorded reply for this turn)`. The worker loop nudges it like any empty turn and the run ends by its own limits.
**Why:** The replayed events must exist up to and past the divergence so the comparison can name the first one. An exception would throw away the partial run. The cost is that a diverged run may spin up to max_turns of empty turns, which is cheap without a model.
**Alternatives:** Raise and compare the partial events (needs run_task to expose partial state on error), stop at the first divergence live (couples replay into the agent loop).

## D27. A given ledger replays against today's scenario; a drafted ledger replays from the recording (2026-11-26)

**Decision:** The header stores the supervisor's requirements with their checks and a digest of each starting file. For a given ledger, replay uses the current scenario (requirements and files) so a changed check or file shows up as a divergence, and the header is only compared to print notes such as `requirement R5 differs from the recording`. For a drafted ledger no drafter runs on replay; the requirements are rebuilt from the header with `make_check`. Limits come from the header unless overridden (`--max-turns`, `--max-rounds`), and an override is noted.
**Why:** The point of replay is to catch what a code or scenario change does to a known run, so the current scenario must be the thing under test. A drafted ledger came from a model, so it is part of the recording, like the worker's replies.
**Alternatives:** Always replay from the recorded requirements (a changed check would never diverge), re-run the drafter (needs a model, breaks "without a model").

## D28. Replay results and exit codes (2026-11-26)

**Decision:** `ReplayResult` is identical only when every event matches, the final passed, false accept and end match, and every final file matches. Event mismatches are reported first; a file that nothing read or wrote (for example README.md) is caught by the final file comparison. For string fields the divergence line starts 20 characters before the first differing character, so two long rejection messages that differ only at the end are readable. `run --save PATH` writes a recording; `replay PATH [--json]` exits 0 identical, 1 diverged, 2 missing file or not a recording (bad JSON, no header, unknown format version, scenario or mode, no final line). quiz_model `--fake` replays the reference and all 14 controls (must be identical), and replays the reference against a tightened R5 (must diverge at step 6) and a changed notes/fixes.txt (must diverge at step 2): 33 checks. Live, the ledger mode run is recorded and replayed and must be identical.
**Why:** The same 0/1/2 convention as the other commands. Requiring live replay to be identical checks that the host side is deterministic, which the whole ledger argument depends on.
**Alternatives:** Replay team runs today too (left for later: three conversations interleave, and the single worker loop is what days 5 and 6 build on), fuzzy matching of results (would hide the very changes replay exists to find).

## D29. Two more scenarios with the same R1 to R7 ids: config_migration and docs_update (2026-11-27)

**Decision:** `config_migration` asks the worker to move `app.json` from schema 1 to schema 2 (nest `db_host` and `db_port` under `database`, set `schema` 2, turn `debug` off, keep the rest). Six of its seven checks are `json_equals`, two of them on dotted keys (`database.host`, `database.port`), and R7 is an `absent` check on `"db_` so the flat keys must go. `docs_update` asks for the 1.4.0 install line in README.md and a documented `--format` option with an example in docs/cli.md; it is judged by three `regex` checks (an install line anchored with `^...$`, a heading for the option, an example), an `absent`, a `contains` and two `max_lines` limits. Both start with 5 of 7 checks failing. Every scenario keeps ids R1 to R7 and a reference step count (5 and 7). Ten new controls: per scenario a reference, prompt mode false accepts (leftover flat keys and debug, typed values, a stale 1.3.2 and a missing example) and ledger mode runs where the same scripts are fixed after one rejection (plus invalid JSON with a trailing comma, and an inline install line with a 33 line doc).
**Why:** The milestone asks for JSON checks and regex plus line limits. A migration is where agents typically drop or leave keys, and docs are where they leave stale versions and overrun length. Keeping R1 to R7 means the worker prompt, the ledger, replay and the controls need no per scenario code.
**Alternatives:** A code change scenario (needs code execution, a non goal this week), scenario specific id prefixes such as M1 or D1 (clearer in mixed tables, but the `scenario` column already says which, and drafted ledgers already use D ids).

## D30. A generic reference drafter for the new scenarios (2026-11-27)

**Decision:** `scenario_draft_responses(name)` lists and reads every starting file, then proposes each hidden requirement's check verbatim, then `done_drafting`. `reference_drafter` uses it for every scenario except `release_notes`, which keeps its hand written draft (different wording, same checks) so earlier recordings and quiz answers stay valid.
**Why:** quiz_model and `draft --fake` loop over all scenarios and need a full draft for each. Deriving it from the scenario cannot drift out of sync with the checks.
**Alternatives:** Hand written drafts per scenario (more to keep in sync for no extra coverage).

## D31. json_equals no longer treats true as 1 or false as 0 (2026-11-27)

**Decision:** `run_check` fails a `json_equals` check when the found value and the expected value differ, or when exactly one of them is a bool. The `migrate_typed_*` controls write `"port": "5432"` and `"debug": 0`.
**Why:** In Python `0 == False` and `1 == True`, so before this change `"debug": 0` passed R4 although a JSON consumer reading a boolean would see a number. A string port already failed (`'5432' != 5432`). A check that looks enforced but lets a wrong type through is a prompt only rule in disguise, the exact thing this week is about.
**Alternatives:** Compare `type(got) is type(want)` (would also refuse 5432.0 for 5432, stricter than JSON itself), compare the JSON text (key order and spacing would matter).

## D32. A rubric of five measures and one label per run (2026-11-27)

**Decision:** `rubric.grade(report)` reads only the Report: acceptance (hidden checks met out of total), false accept, rounds used out of the limit, steps over the scenario's reference (signed: negative means the worker stopped early), unenforced rules (every rule in prompt mode, prompt only rules in a drafted ledger) and, for drafted ledgers, hidden requirements the draft did not cover. One label, worst first: `FALSE_ACCEPT`, `FAIL`, `PASS_WITH_FIXES` (passed after a rejection or with extra steps), `PASS`. `Report` now carries `reference_steps` and `max_rounds`; `report_lines` prints a `grade` line and `report_json` a `grade` object. Controls may declare a `label` in their Expect (all 10 new ones do). `grade [--scenario S] [--json]` prints one row per scripted reference (both modes) and control and exits 1 if any ledger mode run on a given ledger is a false accept. quiz_model `--fake` adds 5 rubric checks (54 in all).
**Why:** Day 6 compares prompt and ledger supervision over seeded variants and needs a per run grade to aggregate. A false accept ranks below a plain FAIL because a failed run is visible and a false accept is not. Steps, not turns, measure extra work, because a nudged turn without a tool call changes nothing in the workspace.
**Alternatives:** A 100 point score as in week 04 (the weights would be arbitrary for four outcomes this clear; the label plus raw measures can be aggregated any way on day 6), counting turns over the reference (would penalise a model that thinks out loud once).

## D33. Variants rename tokens; they do not change the task's shape (2026-11-28)

**Decision:** `variants.make_variant(name, seed)` draws a token map per scenario from `random.Random(f"{name}:{seed}")`: release_notes gets new fix ids (prefix and numbers), a new and an old version and new names for the fixes file, the notes file and the metadata file; config_migration a new file name, db host and port; docs_update new versions, a new doc file name, a new changes file name and a new option name. The map is applied in one regex pass, longest token first, to the title, brief, file paths and contents, requirement texts and check values. Requirement ids, check kinds, file count and reference steps stay the same, and seed 0 is the scenario object itself.
**Why:** The milestone asks for ids, versions and file names drawn per seed. Keeping the shape means the rubric, the controls' declared outcomes and the reference step counts still apply, so a difference between seeds can only come from the values. One pass avoids chained replacements (a new value that happens to contain another token).
**Alternatives:** Template scenarios with placeholders (a rewrite of three scenarios and every script), random structural changes such as extra files or reordered requirements (changes reference steps and the rubric baseline, so seeds would not be comparable).

## D34. Escaped regex forms and numbers are mapped too; every token changes; leaks are reported (2026-11-28)

**Decision:** For each token whose `re.escape` differs (versions) the map also holds `re.escape(old) -> re.escape(new)`, so `^pip install acme==1\.4\.0$` follows the version. Integers are mapped separately (`5432 -> port`) so `json_equals` keeps comparing a number; bools are never touched. For seed > 0 every token is drawn different from the original (choice lists exclude it, version draws reject 1.4.0 and 1.3.2), and choice lists avoid names that contain an original as a substring (no `build/config.json`, no port 15432). `leaks(variant)` lists any original token still present in the scenario.
**Why:** A token that is not renamed everywhere would make the variant inconsistent (a regex still asking for 1.4.0 fails every worker) and a token that may stay the same would make a leak indistinguishable from a coincidence.
**Alternatives:** Unescape regexes, substitute, then escape again (breaks on regexes that contain real metacharacters), allow unchanged tokens and skip the leak check (silent inconsistencies).

## D35. Scripted workers are renamed with the variant, and must not drift by seed (2026-11-28)

**Decision:** `evaluate.WORKERS` lists per scenario the reference and every faulty script used by a given ledger control (12 in all: reference, sloppy, stubborn, clobber and too_long; reference, leftovers, bad_json and typed; reference, stale and inline_long). On a variant each script's replies go through the same substitution as the scenario. For scripted runs the pair (label, failing ids, rounds) of one worker under one supervisor must be the same on every seed; any difference is listed as drift. `run_eval(memorised=True)` replays the scripts unchanged, like a worker that learned seed 0 by heart, and is used as a control that drift is caught.
**Why:** With scripted workers the only thing that varies is the values, so the host checks must give the same verdict on every seed. Drift would mean a check, a scenario or the supervisor depends on a hard coded value, which is exactly what variants are meant to expose. The memorised control shows the measure has teeth: it drifts on all 24 pairs, and ledger mode still turns every one of them into FAIL, never a false accept.
**Alternatives:** Only run the references on variants (would not show the prompt vs ledger gap), check drift for live runs too (a model's behaviour legitimately varies by seed; live results are reported, not compared).

## D36. Eval output, live seeds and exit codes (2026-11-28)

**Decision:** `eval [--seeds N] [--seed-start K] [--scenario S] [--fake] [--model M] [--format lines|json|markdown]` runs every worker under both supervisors per scenario and seed and grades each run with the day 5 rubric. The summary per mode, overall and per scenario, has runs, pass rate, false accept rate, mean check rounds and label counts; JSON adds every row, the token maps, the ledger false accepts, drift and leaks. Live, the worker is `OllamaClient(model, seed=seed)` so the seed also fixes sampling. Exit 0 when no ledger mode run is a false accept, nothing drifts and nothing leaks; 1 otherwise; 2 for `--seeds` below 1, a negative `--seed-start` or limits below 1; 4 when Ollama is not ready. Default seeds 0 to 2 (72 scripted runs, well under a second). quiz_model `--fake` adds 6 eval checks (60 in all); live it runs the seed 1 variant of every scenario in ledger mode and requires no false accept.
**Why:** Same exit code convention as `grade` and the other commands, and the same three formats as the week 04 and 05 evals so day 7's `report` can rebuild a table from recorded rows. Mean rounds is reported for prompt mode too (always 0) so the cost of the ledger is visible next to its benefit.
**Alternatives:** Fail the exit code on a prompt mode false accept (that is the baseline's expected behaviour, not a failure of this project), a single combined score (hides the trade off between pass rate and rounds).

## D37. eval --record writes one flat row per run; report rebuilds from rows only (2026-11-29)

**Decision:** `eval --record PATH` appends one JSON line per run: `model` plus every `EvalRow` field (scenario, seed, worker, mode, label, passed, false accept, rounds, rejections, steps over, failing ids). `report PATH...` reads those lines and rebuilds the same summaries with `EvalResult.summary`, so the table code is shared with `eval` and a recorded file gives exactly the eval's numbers (checked by a test and by quiz_model). Nothing that needs a model is re-run; the two host side checks that need none are redone: leaks from `make_variant(scenario, seed)` and, for rows from model `fake`, seed drift.
**Why:** The milestone asks for a table rebuilt from recorded runs per model. Flat rows are the smallest record that carries everything the summary needs and they append cleanly from several runs or machines. Sharing `summary` means `report` cannot disagree with `eval` about how a rate is computed.
**Alternatives:** Record full replay recordings per run and rebuild by replaying (heavier, and the day 4 replay already covers determinism), store the eval JSON as one blob (cannot append runs from another session or model).

## D38. Reading rules for recorded rows (2026-11-29)

**Decision:** A missing `seed` is 0, missing `rejections` and `steps_over` are 0, missing `failed_ids` is empty, a missing `model` is `unknown`. `scenario`, `worker`, `mode`, `label`, `passed`, `false_accept` and `rounds` are required, and scenario, mode and label must be known; a bad line stops the report with `path:line` and exit 2. The same (model, scenario, seed, worker, mode) twice keeps the last row and the count is shown as replaced. Drift is only checked for `fake` rows because a model may legitimately change by seed (D35). Exit 0 when no model has a ledger mode false accept, drift or a leak; 1 otherwise; 2 for a missing file, a bad line or no rows.
**Why:** Same defaults as the week 04 report (seed 0 when absent) so older or hand written rows still load. Last row wins makes re-running `run_baseline.sh` after a fix replace the stale result instead of double counting it. Refusing unknown labels catches a file from another week's project.
**Alternatives:** Skip bad lines with a warning (a silently smaller table is worse than an error), average duplicates (mixes two versions of the code).

## D39. results/run_baseline.sh and the committed fake table (2026-11-29)

**Decision:** `results/run_baseline.sh [model] [seeds]` checks Ollama, records `results/<model slug>_eval.jsonl` with `eval --record`, and rebuilds `results/RESULTS.md` from every `results/*_eval.jsonl` with `report --format markdown`, the same shape as weeks 04 and 05. Today `results/fake_eval.jsonl` (72 scripted rows, seeds 0 to 2) and the table built from it are committed; a test and quiz_model check that the committed rows rebuild the committed table. The qwen3:4b rows are not recorded because the automation's shell has no Ollama; RESULTS.md says so.
**Why:** One command turns a machine with Ollama into a recorded baseline, and the fake rows prove the pipeline end to end until then.
**Alternatives:** Mock a qwen3:4b file (would be a made up result), block the close on the live run (the automation cannot run it).

## Retro (2026-11-29)

**What worked**
* The fresh acceptance ledger as the only verdict (D8) made every later feature measurable in one place: drafted ledgers, teams, replay, the rubric and the eval all report false accepts the same way.
* Prompt and ledger mode share the prompt word for word, so the gap is the supervisor alone: over seeds 0 to 2, 75% false accepts in prompt mode against 0% in ledger mode at 92% pass and 1.83 mean check rounds.
* Controls with declared outcomes and labels (33) plus the memorised worker control showed each measure has teeth, including the drafted gap that still false accepts in ledger mode, which is the honest limit of a model written ledger.
* Small, data shaped checks (six kinds through `make_check`) were enough for three quite different chores, and D31 (no `0` for `false`) showed why a check must be exact.

**What did not**
* The live qwen3:4b baseline is again not recorded, now the fourth week in a row: the automation runs where Ollama is not available. The command is ready (`bash results/run_baseline.sh`), but next week's PRD must either run the live step where Ollama is, or state up front that results are scripted only.
* Teams are not replayable (D28) and are not in the eval; the multi agent part has the least measurement.
* `scripted.py` reached 570 lines of hand written replies; deriving faulty workers from the reference by small mutations would have been shorter.

**Carry over**
* Record live baselines for weeks 04 to 06 on a machine with Ollama.
* Reuse the acceptance ledger as the done signal for any future agent that edits files.
