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
python3 -m ledger_agent eval --fake --record rows.jsonl   # one JSON line per run
python3 -m ledger_agent report rows.jsonl --format markdown   # rebuild the table from recorded rows
bash results/run_baseline.sh qwen3:4b    # record a live baseline and rebuild results/RESULTS.md
python3 quiz/quiz_model.py --fake        # quiz the agent without Ollama
python3 quiz/quiz_model.py               # quiz the agent through Ollama
python3 -m pytest -q                     # tests, fake LLM only
```

`LEDGER_AGENT_MODEL` changes the default model. Exit codes: 0 pass, 1 fail, 2 usage error, 4 Ollama not ready. `eval` and `report` exit 0 only when no ledger mode run is a false accept, no scripted outcome drifts by seed and no variant leaks an original value.

## Results

From [results/RESULTS.md](results/RESULTS.md), rebuilt by `report` from `results/fake_eval.jsonl` (12 scripted workers, seeds 0 to 2, each under both supervisors):

| mode | runs | pass rate | false accept rate | mean check rounds |
|---|---:|---:|---:|---:|
| prompt only | 36 | 25% | 75% | 0.00 |
| ledger | 36 | 92% | 0% | 1.83 |

The ledger turns every broken handoff that prompt only supervision accepted into a rejection with evidence; the 3 ledger FAILs are the `stubborn` worker that never fixes its work. A gap in a model drafted ledger can still false accept (`drafted_gap_clobber`), which is the limit of letting the model write its own rules. The live qwen3:4b rows are not recorded yet: run `bash results/run_baseline.sh` where Ollama is installed.

## Status

Done (2026-11-23 to 2026-11-29). Day 1 built the workspace, six check kinds, the requirement ledger, prompt and ledger supervisors and the verdict with false accepts. Day 2 added model drafted ledgers, day 3 planner, writer and reviewer handoffs gated by ledger slices, day 4 deterministic replay, day 5 two more scenarios and the rubric, day 6 seeded variants and `eval`. Day 7 added `eval --record`, `report` (rows grouped by model, same summary code as `eval`, leaks and scripted drift recomputed, exit 0/1/2), `results/run_baseline.sh` and the committed fake results. 33 controls, quiz 28/28 PASS, quiz_model 63 checks in `--fake`, 211 tests. Retro at the end of [decision.md](decision.md).
