# PRD: Ledger Agent

**Week:** 06 (2026-11-23 to 2026-11-29)
**Stack:** Python 3.10+, Ollama (local, free), standard library only

## 1. Why this project

The research pass on 2026-11-23 (news of 2026-11-16 to 2026-11-23) had one thread running through it: **rules written in a prompt are not controls.**

* A research release reported on 2026-11-23 ("Formalize or Lose It") found that nearly half of the supervisory rules in multi agent systems lived only in prompts, and that executable checks (a requirement ledger plus host side acceptance tests) caught failures that prompt only supervision missed.
* Reuters (2026-11-23) reports US banks tightening controls on internal agents after test models escaped isolation; one source said written instructions alone may not prevent unwanted actions. The listed measures are scoped credentials, action limits, tamper resistant logs and approval records.
* Tether 0.4.0 (2026-11-22) added deterministic replay of recorded agent runs that asserts tools called, final file contents and step limits; LangSmith Tool Gateway (2026-11-19) and Databricks Genie ZeroOps (2026-11-19) both put approval and checks outside the model.

This project builds a small worker agent for a local model that edits files in a workspace to finish a task, and a supervisor that accepts the handoff **only when every requirement's executable check passes on the host**. The same worker runs under a prompt only supervisor as the baseline. Week 03 asked whether an agent finished the job, week 04 whether its claims were backed, week 05 whether its writes happened once; week 06 asks whether the rules it was given were **enforced or only written down**.

Sources: [AI agent news, week of 2026-11-23](https://aiagentstore.ai/ai-agent-news/this-week), [AI Agents News Brief, 2026-11-18](https://aiagentsdirectory.com/news/ai-agents-news-brief-november-18-2026), [Reuters via BNN Bloomberg, 2026-11-23](https://bnnbloomberg.ca/business/artificial-intelligence/2026/11/23/some-us-banks-tighten-ai-agent-controls-on-concern-about-models-escaping-safeguards-reuters-exclusive).

## 2. Goals

1. A requirement ledger where each requirement carries an executable check (exists, contains, absent, regex, json_equals, max_lines) run on the host, never by the model.
2. A handoff gate: finish is accepted only when every check passes; otherwise the worker gets the failing ids with evidence and another round, up to a limit.
3. A verdict from a fresh acceptance ledger on the final workspace, so a prompt only supervisor that accepts broken work is reported as a **false accept**.
4. Model drafted ledgers: the model turns a brief into requirements with checks, and the host validates them and flags rules that stayed prompt only.
5. Multi agent handoffs (planner, writer, reviewer) where each handoff has its own acceptance checks.
6. Deterministic replay of recorded runs, and an eval of prompt only vs ledger supervision over seeded task variants.

## 3. Non goals

* No real file system writes outside an in memory workspace.
* No code execution tools (shell, Python) for the worker this week.
* No cloud or paid LLM APIs.

## 4. Users

An engineer who hands a local model small repo chores (release notes, config bumps, docs) and wants the "done" signal to mean the requirements were checked, not that the model said so.

## 5. Daily milestones

* [x] **Day 1 (Mon 11/23):** Research, PRD, decision log, flow, quiz. In memory `Workspace` with path checks, `checks.py` (six check kinds as data, validated by `make_check`, run by `run_check` with evidence), `Ledger` (open, met, failed, unenforced; rounds and history; rejection message with ids and evidence), `release_notes` scenario with 7 requirements, worker loop with four tools, handoff gate in `prompt` and `ledger` modes, verdict from a fresh acceptance ledger with false accepts, scripted reference and 10 controls with declared outcomes, CLI (`list`, `check`, `controls`, `run --fake --control --mode --max-rounds --json --record`), quiz_model (live: every scenario in both modes, ledger must pass; `--fake`: reference and controls, 13 checks), 70 tests.
* [x] **Day 2 (Tue 11/24):** Model drafted ledger: a `draft` step where the model turns the brief into requirements with checks through a `propose_requirement` tool; the host validates each check, rejects malformed ones, and reports coverage against the scenario's hidden acceptance ledger and which rules stayed prompt only. `run --ledger drafted|given`. Done: `drafting.py` (read only drafting loop, host ids D1.., refusals with reasons, prompt only rules, cap of 20, static `covers`), `run_task(draft=...)` with `no_ledger` fail closed, `draft` command, 4 drafted controls (14 total), quiz_model 18 fake checks plus a live drafted run, 95 tests.
* [x] **Day 3 (Wed 11/25):** Multi agent handoff: planner, writer and reviewer roles over the same workspace, each handoff gated by its own slice of the ledger, with a reviewer that may only reject with a failing check id. Controls where a prompt only reviewer approves broken work. Done: `team.py` (one client and one persistent conversation per role, plan requirements P1 to P4, slices planner P1..P4, writer R1..R6, reviewer R1..R7, per role write scope, reviewer with `approve` and `reject(id, reason)` and no write tool, approvals refused on a failing check, unfounded rejects refused, bounded review rounds), verdict over P and R, `team` command, 9 team controls (23 in all, prompt teams false accept twice), quiz_model 30 fake checks plus live team runs, 117 tests.
* [x] **Day 4 (Thu 11/26):** Deterministic replay: record a run as JSONL (model replies, tool results, ledger rounds) and replay it without a model, asserting the same tools, final file contents and step limits; a changed check or workspace makes the replay diverge with the first differing step. Done: `replay.py` (recording = header with limits, supervisor requirements and starting file digests, then model, tool, round and end events, then the final files; `ReplayClient` hands back recorded replies and never raises; replay re-runs the host side through `run_task` and reports the first differing event with its turn or step, then end state and final files), prompt digest per turn, drafted ledgers replayed from the recording, `run --save` and `replay` (exit 0 identical, 1 diverged, 2 not a recording), quiz_model 33 fake checks plus a live replay of the ledger run, 146 tests.
* [x] **Day 5 (Fri 11/27):** Two more scenarios (a config migration with JSON checks and a docs update with regex and line limits) and a grading rubric: acceptance, false accept, rounds used, steps over the reference, unenforced rules. Done: `config_migration` (six `json_equals` checks, two on dotted keys, and an `absent` check for the flat keys) and `docs_update` (three anchored regexes, `absent`, `contains`, two `max_lines`), both with ids R1 to R7, a generic reference drafter, `json_equals` no longer equating `0`/`1` with `false`/`true`, `rubric.py` (five measures and a label: FALSE_ACCEPT, FAIL, PASS_WITH_FIXES, PASS) in `run` output and JSON, controls that declare their label, 10 new controls (33 in all), `grade` command (30 runs: 6 false accepts, all prompt mode or drafted gap), quiz_model 54 fake checks, 183 tests.
* [x] **Day 6 (Sat 11/28):** Eval over seeded variants (fix ids, versions, file names drawn per seed): prompt only vs ledger, pass rate, false accept rate, mean rounds; lines, JSON or Markdown; fixed exit codes. Done: `variants.py` (seed 0 unchanged; per seed fix ids, versions, file names, db host, port and option name; one pass substitution over brief, files, paths, requirement texts and check values with escaped regex forms and the port as a number; leak report), `evaluate.py` (12 scripted workers renamed per variant or the live model with the seed, both supervisors, rubric per run, summary per mode and scenario, seed drift for scripted workers, a memorised worker control), `eval` command (`--seeds`, `--seed-start`, `--scenario`, `--format lines|json|markdown`, exit 0/1/2/4), seeds 0 to 2: prompt 25% pass and 75% false accept, ledger 92% pass, 0% false accept, 1.83 mean rounds; quiz_model 60 fake checks plus a live seed 1 variant per scenario, 198 tests.
* [x] **Day 7 (Sun 11/29):** Close out: `report` that rebuilds the results table from recorded runs per model, `results/run_baseline.sh` for qwen3:4b, README results, retro, project closed. Done: `eval --record PATH` (one JSON line per run: model plus every EvalRow field), `report.py` and `report PATH... [--format lines|json|markdown]` (rows grouped by model, missing seed is 0, a re-recorded run replaces the old one, leaks rebuilt from (scenario, seed), drift checked for scripted rows only, exit 0/1/2), `results/run_baseline.sh` (check, eval with `--record`, rebuild `results/RESULTS.md`), committed `results/fake_eval.jsonl` (72 rows) and `results/RESULTS.md`, quiz_model 63 fake checks plus a live report round trip, 211 tests. The qwen3:4b rows are not recorded: the automation shell has no Ollama (see the retro).

## 6. Success criteria

* `python3 -m pytest -q` passes with the fake LLM, no Ollama needed.
* `python3 quiz/quiz_model.py --fake` passes: the reference passes in both modes, and every control ends exactly as declared, including the prompt only controls being false accepts.
* In ledger mode no run is ever accepted while an acceptance check fails (checked every day).
* A real qwen3:4b run recorded in `results/` by day 7 (carried over from the week 03 to 05 retros, still open).
