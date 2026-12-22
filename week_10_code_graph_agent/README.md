# Code Graph Agent (week 10)

An agent that answers questions about a Python repository (who calls this, what is affected if it changes, what inherits from it) through a code graph built with `ast`, compared with the same agent using only `grep` and `read_file`. The graph follows imports under other names, `self` and `super()`, and keeps every call it cannot type as an unresolved site instead of guessing. Answers are checked against names written by hand.

Prompted by Google's SpannerCG release (2026-12-19), which claims up to 50 percent fewer tokens and 65 percent fewer tool calls for coding agents, and the CodeCompass study (arXiv 2602.20048).

Status: day 1 of 7. See [PRD.md](PRD.md) for the plan, [decision.md](decision.md) for the reasoning and [flow.md](flow.md) for the diagram.

## Run it

Needs Python 3.10+ and, for live runs, [Ollama](https://ollama.com) with a model that supports tools.

```bash
cd week_10_code_graph_agent/src
python3 -m code_graph_agent index                       # what the graph holds, and the 7 unresolved sites
python3 -m code_graph_agent query callers connect --depth 3
python3 -m code_graph_agent controls                    # 14 scripted runs, no Ollama
ollama pull qwen3:4b
python3 -m code_graph_agent run --scenario impact_connect --mode graph
python3 -m code_graph_agent run --scenario impact_connect --mode files
cd .. && python3 -m pytest -q && python3 quiz/quiz_model.py --fake
```

Set `CODEGRAPH_MODEL` or pass `--model` to use another model.

## Questions

| Scenario | Question | What text search misses |
| --- | --- | --- |
| `callers_to_cents` | Who calls `shop.money.to_cents` directly? | `pricing.py` imports it as `cents` |
| `impact_connect` | What is affected if `shop.db.connect` changes? | callers three levels up in four files |
| `subclasses_order` | What inherits from `shop.models.Order`? | `GiftOrder` names `RushOrder` as its base |

## Rules

| Rule | Meaning |
| --- | --- |
| G1 | No symbol by that name; close names are suggested |
| G2 | The name matches several symbols; the candidates are listed |
| G3 | `subclasses` asked of something that is not a class |
| T1 | The tool is not available in this mode |
| F1, F2 | No such file; bad regular expression |
| A1 | A name in the answer matches nothing, or several things |

## Day 1 results (scripted controls)

| Question | Graph calls | Graph context tokens | Files calls | Files context tokens |
| --- | --- | --- | --- | --- |
| callers_to_cents | 2 | 1212 | 5 | 2102 |
| impact_connect | 2 | 1308 | 8 | 4992 |
| subclasses_order | 2 | 1132 | 2 | 560 |

The graph wins where text search needs reads to find the enclosing function, and loses where one grep shows the answer, because graph mode sends twice the tool schemas on every turn. Live runs with qwen3:4b are pending.
