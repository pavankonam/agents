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
python3 quiz/quiz_model.py --fake        # quiz the agent without Ollama
python3 quiz/quiz_model.py               # quiz the agent through Ollama
python3 -m pytest -q                     # tests, fake LLM only
```

`LEDGER_AGENT_MODEL` changes the default model. Exit codes: 0 pass, 1 fail, 2 usage error, 4 Ollama not ready.

## Status

Day 2 of 7: workspace, six check kinds, requirement ledger, `release_notes` scenario with 7 requirements, prompt and ledger supervisors, verdict with false accepts. Day 2 added model drafted ledgers: the model proposes requirements with checks, the host validates each one (refusing malformed, duplicate or escaping checks with the reason), keeps rules without a check as prompt only, and measures coverage of the hidden acceptance ledger; `run --ledger drafted` supervises with the draft while the verdict stays hidden, so a gap shows up as a false accept even in ledger mode. 14 controls, quiz_model 18 checks in `--fake`, 95 tests. Next: planner, writer and reviewer handoffs, each gated by its own slice of the ledger.
