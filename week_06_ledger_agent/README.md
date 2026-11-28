# Week 06: Ledger Agent

A worker agent for a local model that edits files in a workspace, and a supervisor that accepts the handoff **only when every requirement's executable check passes on the host**. The same worker under a prompt only supervisor is the baseline, and the verdict always comes from a fresh acceptance ledger on the final files, so accepted broken work shows up as a **false accept**.

Inspired by the 2026-11-23 report that nearly half of multi agent supervisory rules live only in prompts, and by bank agent controls built on the idea that written instructions alone do not stop unwanted actions. See [PRD.md](PRD.md), [decision.md](decision.md) and [flow.md](flow.md).

## Run it

Needs Python 3.10+ and, for live runs, [Ollama](https://ollama.com) with a tool calling model.

```bash
cd week_06_ledger_agent
export PYTHONPATH=src
ollama pull qwen3:4b                     # once
python3 -m ledger_agent check            # Ollama up, model pulled?
python3 -m ledger_agent list             # scenarios and requirements
python3 -m ledger_agent run              # live, ledger mode
python3 -m ledger_agent run --mode prompt
python3 -m ledger_agent run --fake       # scripted reference, no Ollama
python3 -m ledger_agent controls         # every scripted control vs its declared outcome
python3 -m ledger_agent run --control sloppy_prompt   # see a false accept
python3 -m ledger_agent draft            # the model drafts its own ledger; coverage vs the hidden one
python3 -m ledger_agent draft --fake     # scripted drafter, 7/7 coverage
python3 -m ledger_agent run --ledger drafted          # draft first, then supervise with the draft
python3 -m ledger_agent run --control drafted_gap_clobber   # a gap in the draft becomes a false accept
python3 -m ledger_agent team             # planner, writer, reviewer through the model, ledger gates
python3 -m ledger_agent team --mode prompt   # same team, every handoff taken at its word
python3 -m ledger_agent team --fake      # scripted reference team
python3 -m ledger_agent team --control team_clobber_ledger   # the reviewer gate catches what the writer slice does not
python3 -m ledger_agent run --control sloppy_ledger --save run.jsonl   # record a replayable run
python3 -m ledger_agent replay run.jsonl                 # re-run without a model: IDENTICAL, exit 0
python3 -m ledger_agent replay run.jsonl --max-rounds 1  # DIVERGED at step 5, exit 1
python3 -m ledger_agent run --scenario config_migration            # JSON migration, live
python3 -m ledger_agent run --fake --scenario docs_update           # regex and line limits, scripted
python3 -m ledger_agent run --control migrate_typed_prompt          # "5432" and 0 look right, false accept
python3 -m ledger_agent grade            # rubric row for every scripted reference and control
python3 -m ledger_agent grade --scenario docs_update --json
python3 -m ledger_agent eval --fake      # prompt vs ledger over seeds 0 to 2, scripted workers
python3 -m ledger_agent eval --seeds 5 --format markdown   # live model, seed passed to Ollama
python3 -m ledger_agent eval --fake --scenario docs_update --seed-start 3 --format json
python3 quiz/quiz_model.py --fake        # quiz the agent without Ollama
python3 quiz/quiz_model.py               # quiz the agent through Ollama
python3 -m pytest -q                     # tests, fake LLM only
```

`LEDGER_AGENT_MODEL` changes the default model. Exit codes: 0 pass, 1 fail, 2 usage error, 4 Ollama not ready. `eval` exits 0 only when no ledger mode run is a false accept, no scripted outcome drifts by seed and no variant leaks an original value.

## Status

Day 6 of 7: workspace, six check kinds, requirement ledger, three scenarios with 7 requirements each, prompt and ledger supervisors, verdict with false accepts. Day 2 added model drafted ledgers (host validated proposals, prompt only rules kept visible, coverage of the hidden ledger). Day 3 added teams: a planner, a writer and a reviewer, each handoff gated by its own ledger slice, with a reviewer that can only reject by naming a failing check. Day 4 added deterministic replay: `run --save` records the run (model replies with a prompt digest per turn, exact tool results, check round statuses, end, final files) and `replay` re-runs it without a model, naming the first differing event when a check, a starting file, the prompt or a limit changed. Day 5 added two scenarios, `config_migration` (JSON checks on nested keys, flat keys must go, `0` is not `false`) and `docs_update` (anchored regexes and line limits), and a grading rubric: every run gets acceptance, false accept, rounds used, steps over the reference, unenforced rules and one label (FALSE_ACCEPT, FAIL, PASS_WITH_FIXES, PASS). `grade` prints a row per scripted run: 30 runs, 6 false accepts, none in ledger mode on a given ledger. Day 6 added seeded variants (fix ids, versions, file names, host, port and option name drawn per seed, seed 0 unchanged, leaks reported) and `eval`, which runs every scripted worker renamed for the variant (or the live model with the seed) under both supervisors. Over seeds 0 to 2 with scripted workers: prompt mode 25% pass and 75% false accept, ledger mode 92% pass, 0% false accept, 1.83 mean check rounds, no seed drift. 33 controls, quiz_model 60 checks in `--fake`, 198 tests. Next: `report` from recorded runs and a real qwen3:4b baseline.
