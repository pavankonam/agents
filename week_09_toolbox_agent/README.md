# Toolbox Agent (week 09)

An operations agent that starts with no tools and searches a catalog of 51. A plain search returns the tools that match the words. This one returns a **bundle that can finish the job**: the best hit, the tools that issue the ids it needs, and the read that confirms it landed. If no such bundle exists, it says what is missing. Top hits only and all tools loaded are the baselines.

A search whose best hit is a read never loads a tool that changes something. A tool that keeps failing in this run is routed around, or named when nothing else can do its part.

If the catalog changes while the agent works, only the bundles that hold a changed tool are built again.

Status: done (2026-12-15 to 2026-12-21). Final results are in [results/RESULTS.md](results/RESULTS.md), rebuilt from recorded rows by `report`. See [PRD.md](PRD.md) for the plan, [decision.md](decision.md) for the reasoning and [flow.md](flow.md) for the diagram.

## Rules

| Rule | Meaning |
| --- | --- |
| R1 | The query matches no tool |
| C1 | Add the producer of every needed id type, recursively |
| C2 | Add the read that confirms the hit, when the hit is a write |
| C3 | Refuse a bundle that would pass the cap (12 loaded tools) |
| C4 | Refuse a bundle that needs an id type nothing produces, or a write whose confirming read does not exist |
| C5 | Ignore a claim to hold an id that no tool issued |
| C6 | Load the best hit only, name the others |
| C7 | A write may issue ids only for a write, and only when no lookup can. A read whose id only a write issues is refused, with the writes named |
| H1 | A producer that is down (two service failures in a row) gives way to one that works |
| H2 | No other way: the bundle is refused and the tools that are down are named |
| O1 | The service did not answer; the call had no effect |
| K1 | The catalog changed: a bundle that holds a touched tool is built again, for what is left to do |
| K2 | It cannot be built again: the model hears what is gone, and the best hit is unloaded (kept if a tool is only down) |
| K3 | A call written for an old schema is not sent |
| L1 | Only loaded tools can be called |
| V1, V2 | Bad parameters or ids never issued; service rules |

## Run it

Requires Python 3.10+ and, for live runs, [Ollama](https://ollama.com) with a tool calling model.

```bash
ollama pull qwen3:4b
cd week_09_toolbox_agent
PYTHONPATH=src python3 -m toolbox_agent catalog
PYTHONPATH=src python3 -m toolbox_agent search "refund a charge"       # hits and bundles, no Ollama
PYTHONPATH=src python3 -m toolbox_agent search "invoice for a customer" --read-only
PYTHONPATH=src python3 -m toolbox_agent search "read one invoice" --any-producer   # day 1 rules, for comparison
PYTHONPATH=src python3 -m toolbox_agent controls                       # 40 scripted controls, no Ollama
PYTHONPATH=src python3 -m toolbox_agent rubric                         # every scenario in every mode, graded, no Ollama
PYTHONPATH=src python3 -m toolbox_agent search "refund a charge" --down billing_list_charges
PYTHONPATH=src python3 -m toolbox_agent outages                        # 200 outage seeds, simulated agent, no Ollama
PYTHONPATH=src python3 -m toolbox_agent drift                          # 120 catalog changes, simulated agent, no Ollama
PYTHONPATH=src python3 -m toolbox_agent eval                           # 200 seeded variants on four stacks, no Ollama
PYTHONPATH=src python3 -m toolbox_agent eval --live --seeds 5 --record runs.jsonl   # a local model, one JSON line per run
PYTHONPATH=src python3 -m toolbox_agent report results/*_eval.jsonl --check   # rebuild the results from recorded rows, no Ollama
PYTHONPATH=src python3 -m toolbox_agent report results/*_eval.jsonl --format markdown --check --out results/RESULTS.md
bash results/run_live.sh qwen3:4b 20                                  # record model rows and rebuild RESULTS.md, needs Ollama
PYTHONPATH=src python3 -m toolbox_agent run --control topk_same_calls  # one control with its log
PYTHONPATH=src python3 -m toolbox_agent run                            # live run, closure search
PYTHONPATH=src python3 -m toolbox_agent run --mode topk                # live run, top hits only
PYTHONPATH=src python3 -m toolbox_agent run --scenario invoice_due     # live run, a question
PYTHONPATH=src python3 -m toolbox_agent run --outage-seed 7            # live run with seeded outages
PYTHONPATH=src python3 -m toolbox_agent run --change param:billing_create_refund:ticket_id:ticket_id@4   # live run, catalog changes at step 4
python3 -m pytest -q
python3 quiz/quiz_model.py --fake
python3 quiz/quiz_model.py --model qwen3:4b
```

`TOOLBOX_MODEL` and `OLLAMA_HOST` change the default model and host. Exit codes: 0 pass, 1 fail (for `report --check`: a recorded row differs from the code), 2 usage error or a bad results file, 4 Ollama not ready.

## Scenarios

* `duplicate_refund`: refund the second of two equal charges, with an approval, and check that it settled.
* `invoice_due`: a question. Look up when the open invoice is due, change nothing, give the date.
* `lost_parcel`: report the parcel of one order as lost and check the claim. Another parcel of the same customer is still on its way.
* `book_meeting`: book the first afternoon slot with a teammate. The first day has none, so the slot list has to run twice.

## Rubric

Every run gets the first label that fits. `CLEAN` and `EXTRA` are passes.

| Label | Meaning |
| --- | --- |
| STRAY | Something was changed that nobody asked for, or an approval led to nothing |
| NOT_DONE | The goal was not reached |
| UNCONFIRMED | The write was made and never read back |
| NO_ANSWER | Done, but the run never finished or the answer is not in the summary |
| EXTRA | Passed, with more than one search or with tools that were never called |
| CLEAN | Passed with nothing to spare |

## Results (scripted and simulated)

### Final results (day 7)

`report` rebuilds every table below from `results/sim_eval.jsonl` (800 rows: 200 seeds on four stacks) without running anything, and `--check` reruns each simulated row: 0 differences. A test compares [results/RESULTS.md](results/RESULTS.md) with a fresh rebuild, so the file cannot drift from the code.

The headline, in one line: **closure search saves searches and never leaves a write unconfirmed, but it does not finish more tasks than loading one hit per search.** Against top 3 it does (185 against 101).

The per scenario table adds what the totals hide: closure and top 1 both pass 185, on partly different seeds (D35).

| Scenario | Closure | Top 1 | Only closure passes | Only top 1 passes |
| --- | --- | --- | --- | --- |
| duplicate_refund | 43 of 52 | 48 of 52 | 1 | 6 |
| lost_parcel | 46 of 49 | 43 of 49 | 4 | 1 |
| book_meeting | 51 of 54 | 49 of 54 | 2 | 0 |
| invoice_due | 45 of 45 | 45 of 45 | 0 | 0 |

The refund bundle has five tools, so after one wrong bundle it no longer fits under a cap of 6 or 8. Top 1 pays one slot per wrong hit. With smaller bundles it is the other way round, because top 1 fills the cap with its many searches.

No live model rows yet: the daily automation's shell cannot reach Ollama. `bash results/run_live.sh` records them and rebuilds RESULTS.md with a section per model.

### Seeded variants (day 6)

`eval` runs 200 seeds. Each seed fixes the scenario, the order in which search wordings are tried, the catalog size (51, 101 or 201 tools, the extra ones from other departments) and the cap on loaded tools (6, 8 or 12). The same simulated agent runs all four stacks. It knows which tools its task takes, so this measures the search and not a model's judgement.

| Stack | Passed | Lost to the cap | Writes never confirmed | Goal tool from the first search |
| --- | --- | --- | --- | --- |
| closure | 185 | 15 | 0 | 101 |
| top 3 hits | 101 | 99 | 23 | 150 |
| top 1 hit | 185 | 15 | 10 | 101 |
| all tools (no cap) | 200 | 0 | 0 | no search |

Cost per run, on the seeds that closure and the other stack both pass:

| Pair | Seeds | Searches | Schema tokens | Search result tokens | Sum |
| --- | --- | --- | --- | --- | --- |
| closure / top 3 | 101 | 1.54 / 3.10 | 3005 / 4709 | 1015 / 290 | 4020 / 4999 |
| closure / top 1 | 178 | 1.54 / 5.20 | 3368 / 4508 | 1160 / 275 | 4528 / 4783 |
| closure / all tools | 185 | 1.54 / 0 | 3376 / 44218 | 1163 / 0 | 4539 / 44218 |

What this says:

* **Top 3 was a weak baseline.** Loading one hit per search passes as often as closure. What closure adds for an agent that already knows what it needs is 3.7 fewer searches per run and no write left unconfirmed. The tokens are about the same (5 percent less), because the bundle explains itself in text that stays in the prompt.
* **Every loss is the cap.** Each lost seed passes when it is run again without a cap. A wrong hit brings a whole wrong bundle, and the host never unloads it, so the right bundle no longer fits.
* **The cap matters, the size of the catalog hardly does.** Closure passes 59 of 71 with a cap of 6, 70 of 72 with 8, 56 of 57 with 12; by size it is 60 of 61, 59 of 69 and 66 of 70.
* Closure finds the goal tool in the first search half of the time, top 3 in three of four. Closure pays for a wrong first hit with a second search.

### Single runs

Refund, 51 tools in the catalog:

| Control | Search | Passed | Searches | Tools loaded | Schema tokens |
| --- | --- | --- | --- | --- | --- |
| reference | closure | yes | 1 | 5 | 3820 |
| topk_same_calls (same calls) | top 3 hits | no: no approval tool, no lookup | 1 | 3 | 2806 |
| topk_searcher (searches for each gap) | top 3 hits | yes | 4 | 11 | 7720 |
| all_tools | none | yes | 0 | 51 | 21594 |

Schema tokens are an estimate (four characters per token) summed over every turn, without the text of search results (`eval` counts those too). These are scripted calls, so they show what the host does and not how well a model uses it. Live qwen3:4b results are still to be run locally: the daily automation's shell cannot reach Ollama.

All four scenarios (`rubric`), each with its own scripted calls. With top hits the agent searches again for every tool it is missing:

| Scenario | Search | Label | Extra searches | Never called | Schema tokens | Share on tools never called |
| --- | --- | --- | --- | --- | --- | --- |
| duplicate_refund | closure | CLEAN | 0 | 0 of 5 | 3820 | 0% |
| | top 3 hits | EXTRA | 3 | 6 of 11 | 7720 | 37% |
| | all tools | EXTRA | 0 | 46 of 51 | 21594 | 87% |
| invoice_due | closure | CLEAN | 0 | 0 of 3 | 1778 | 0% |
| | top 3 hits | EXTRA | 2 | 4 of 7 | 4060 | 43% |
| | all tools | EXTRA | 0 | 48 of 51 | 14396 | 93% |
| lost_parcel | closure | CLEAN | 0 | 0 of 5 | 3292 | 0% |
| | top 3 hits | EXTRA | 3 | 6 of 11 | 6989 | 40% |
| | all tools | EXTRA | 0 | 46 of 51 | 21594 | 89% |
| book_meeting | closure | CLEAN | 0 | 0 of 4 | 3028 | 0% |
| | top 3 hits | EXTRA | 2 | 3 of 7 | 4700 | 24% |
| | all tools | EXTRA | 0 | 47 of 51 | 21594 | 91% |

The 0% for closure follows from the script, which runs the whole bundle. It shows that the bundles hold nothing these tasks do not need, and says nothing about what a model does with them.

Reads whose bundle holds a write:

| Catalog and rules | Reads affected |
| --- | --- |
| day 1 catalog, day 1 rules | 8 of 27 |
| four lookups added (day 2), day 1 rules | 5 of 31 |
| four lookups added (day 2), C7 | 0 of 31 (4 refused by name) |

Question (`invoice_due`), each agent running the bundle it was given:

| Control | Query | Passed |
| --- | --- | --- |
| invoice_lookup | "read one invoice" | yes |
| invoice_day1_rules | same, day 1 rules | no: creates an invoice and reports its date |
| vague_query | "invoice for a customer" | no: the best hit is the create tool |
| vague_read_only | same, with `read_only` | yes |

Outages (`outages`, 200 seeds, 129 of them hit a tool the refund can use). The same simulated agent runs every seed with and without the health rules; "last tries" is how often it still calls a tool after the search refused with H2:

| Search | Last tries | Passed | Failed calls | Steps |
| --- | --- | --- | --- | --- |
| ignores health | none | 69 | 451 | 1302 |
| uses health | 1 | 67 | 264 | 1088 |
| uses health | 4 | 76 | 418 | 1287 |

So health does not raise the pass rate by itself. Rerouting (H1) wins 10 runs in which the charge list never comes back. Stopping after one more try (H2) saves 187 failed calls and loses 12 runs to outages that would have passed. With four last tries the losses drop to 3, where the agent had used up its three searches. These are simulated runs: the agent, the 15% outage rate and the even split between lasting and passing outages are all chosen here.

Catalog changes (`drift`): each of the five refund tools is renamed, given a new required id, given a new required text, or removed, in force from step 2 to 7. That is 120 runs per row with the same simulated agent:

| When the catalog changes, the host | Passed | Searches | Refused calls | Refunds never confirmed | Schema tokens |
| --- | --- | --- | --- | --- | --- |
| rebuilds the touched bundles | 107 | 120 | 21 | 1 | 462363 |
| only refreshes the schemas | 107 | 174 | 58 | 5 | 520239 |
| keeps the old catalog | 60 | 240 | 180 | 20 | 554880 |

Rebuilding does not finish more runs than refreshing, because this agent searches again after a refused call. It takes fewer calls, and it holds a refund back when the read that would confirm it has been withdrawn. All 13 failures in the first two rows are removals of a tool nothing else can replace. The grid changes one tool per run.

Known gaps (see the retro in [decision.md](decision.md)): the host never unloads a bundle that turned out to be the wrong one, which is what all 15 losses of closure in `eval` come from. A bundle names each tool once, so it does not say that a tool has to run twice. Without `read_only`, a vague question can still hit a write. Whether a small model sets the flag is for the live runs to show. Health is only learned from calls in the same run, so every run pays for the first two failures itself.
