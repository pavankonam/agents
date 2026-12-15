# Toolbox Agent (week 09)

An operations agent that starts with no tools and searches a catalog of 46. A plain search returns the tools that match the words. This one returns a **bundle that can finish the job**: the best hit, the tools that issue the ids it needs, and the read that confirms it landed. If no such bundle exists, it says what is missing. Top hits only and all tools loaded are the baselines.

Status: day 1 of 7 (typed catalog and closure search). See [PRD.md](PRD.md) for the plan, [decision.md](decision.md) for the reasoning and [flow.md](flow.md) for the diagram.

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
| L1 | Only loaded tools can be called |
| V1, V2 | Bad parameters or ids never issued; service rules |

## Run it

Requires Python 3.10+ and, for live runs, [Ollama](https://ollama.com) with a tool calling model.

```bash
ollama pull qwen3:4b
cd week_09_toolbox_agent
PYTHONPATH=src python3 -m toolbox_agent catalog
PYTHONPATH=src python3 -m toolbox_agent search "refund a charge"       # hits and bundles, no Ollama
PYTHONPATH=src python3 -m toolbox_agent controls                       # 12 scripted controls, no Ollama
PYTHONPATH=src python3 -m toolbox_agent run --control topk_same_calls  # one control with its log
PYTHONPATH=src python3 -m toolbox_agent run                            # live run, closure search
PYTHONPATH=src python3 -m toolbox_agent run --mode topk                # live run, top hits only
python3 -m pytest -q
python3 quiz/quiz_model.py --fake
python3 quiz/quiz_model.py --model qwen3:4b
```

`TOOLBOX_MODEL` and `OLLAMA_HOST` change the default model and host. Exit codes: 0 pass, 1 fail, 2 usage error, 4 Ollama not ready.

## Day 1 results (scripted)

| Control | Search | Passed | Searches | Tools loaded | Schema tokens |
| --- | --- | --- | --- | --- | --- |
| reference | closure | yes | 1 | 5 | 3575 |
| topk_same_calls (same calls) | top 3 hits | no: no approval tool, no lookup | 1 | 3 | 2543 |
| topk_searcher (searches for each gap) | top 3 hits | yes | 4 | 11 | 7475 |
| all_tools | none | yes | 0 | 46 | 19554 |

Schema tokens are an estimate (four characters per token) summed over every turn, without the text of search results. These are scripted calls, so they show what the host does and not how well a model uses it. Live qwen3:4b results are still to be run locally: the daily automation's shell cannot reach Ollama.

Known gap, planned for day 2: searching for a read can load a write, because only the write issues the id.
