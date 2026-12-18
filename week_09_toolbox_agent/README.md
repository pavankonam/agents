# Toolbox Agent (week 09)

An operations agent that starts with no tools and searches a catalog of 51. A plain search returns the tools that match the words. This one returns a **bundle that can finish the job**: the best hit, the tools that issue the ids it needs, and the read that confirms it landed. If no such bundle exists, it says what is missing. Top hits only and all tools loaded are the baselines.

A search whose best hit is a read never loads a tool that changes something. A tool that keeps failing in this run is routed around, or named when nothing else can do its part.

Status: day 3 of 7 (tool health). See [PRD.md](PRD.md) for the plan, [decision.md](decision.md) for the reasoning and [flow.md](flow.md) for the diagram.

## Rules

| Rule | Meaning |
| --- | --- |
| R1 | The query matches no tool |
| C1 | Add the producer of every needed id type, recursively |
| C2 | Add the read that confirms the hit, when the hit is a write |
| C3 | Refuse a bundle that would pass the cap (12 loaded tools) |
| C4 | Refuse a bundle that needs an id type nothing produces |
| C5 | Ignore a claim to hold an id that no tool issued |
| C6 | Load the best hit only, name the others |
| C7 | A write may issue ids only for a write, and only when no lookup can. A read whose id only a write issues is refused, with the writes named |
| H1 | A producer that is down (two service failures in a row) gives way to one that works |
| H2 | No other way: the bundle is refused and the tools that are down are named |
| O1 | The service did not answer; the call had no effect |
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
PYTHONPATH=src python3 -m toolbox_agent controls                       # 24 scripted controls, no Ollama
PYTHONPATH=src python3 -m toolbox_agent search "refund a charge" --down billing_list_charges
PYTHONPATH=src python3 -m toolbox_agent outages                        # 200 outage seeds, simulated agent, no Ollama
PYTHONPATH=src python3 -m toolbox_agent run --control topk_same_calls  # one control with its log
PYTHONPATH=src python3 -m toolbox_agent run                            # live run, closure search
PYTHONPATH=src python3 -m toolbox_agent run --mode topk                # live run, top hits only
PYTHONPATH=src python3 -m toolbox_agent run --scenario invoice_due     # live run, a question
PYTHONPATH=src python3 -m toolbox_agent run --outage-seed 7            # live run with seeded outages
python3 -m pytest -q
python3 quiz/quiz_model.py --fake
python3 quiz/quiz_model.py --model qwen3:4b
```

`TOOLBOX_MODEL` and `OLLAMA_HOST` change the default model and host. Exit codes: 0 pass, 1 fail, 2 usage error, 4 Ollama not ready.

## Scenarios

* `duplicate_refund`: refund the second of two equal charges, with an approval, and check that it settled.
* `invoice_due`: a question. Look up when the open invoice is due, change nothing, give the date.

## Results so far (scripted)

Refund, 51 tools in the catalog:

| Control | Search | Passed | Searches | Tools loaded | Schema tokens |
| --- | --- | --- | --- | --- | --- |
| reference | closure | yes | 1 | 5 | 3820 |
| topk_same_calls (same calls) | top 3 hits | no: no approval tool, no lookup | 1 | 3 | 2806 |
| topk_searcher (searches for each gap) | top 3 hits | yes | 4 | 11 | 7720 |
| all_tools | none | yes | 0 | 51 | 21594 |

Schema tokens are an estimate (four characters per token) summed over every turn, without the text of search results. These are scripted calls, so they show what the host does and not how well a model uses it. Live qwen3:4b results are still to be run locally: the daily automation's shell cannot reach Ollama.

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

Known gap: without `read_only`, a vague question can still hit a write. Whether a small model sets the flag is for the live runs to show. Health is only learned from calls in the same run, so every run pays for the first two failures itself.
