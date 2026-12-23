# Code Graph Agent (week 10)

An agent that answers questions about a Python repository (who calls this, what is affected if it changes, what inherits from it) through a code graph built with `ast`, compared with the same agent using only `grep` and `read_file`. The graph follows imports under other names, `self` and `super()`, and types values where the source states it (constructor calls, annotations, literals). Every call it still cannot type is reported with a reason, as a possible caller or as a dynamic dispatch gap, instead of guessed. Answers are checked against names written by hand.

Prompted by Google's SpannerCG release (2026-12-19), which claims up to 50 percent fewer tokens and 65 percent fewer tool calls for coding agents, and the CodeCompass study (arXiv 2602.20048).

Status: day 2 of 7. See [PRD.md](PRD.md) for the plan, [decision.md](decision.md) for the reasoning and [flow.md](flow.md) for the diagram.

## Run it

Needs Python 3.10+ and, for live runs, [Ollama](https://ollama.com) with a model that supports tools.

```bash
cd week_10_code_graph_agent/src
python3 -m code_graph_agent index                       # what the graph holds, and the 4 sites it cannot type
python3 -m code_graph_agent query callers connect --depth 3
python3 -m code_graph_agent query callers Store.get        # an edge, a possible caller and a gap
python3 -m code_graph_agent controls                    # 17 scripted runs, no Ollama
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
| `callers_subtotal` | Who calls `shop.models.Order.subtotal` directly? | nothing for grep; the graph's edges miss `apply_discount`, which calls it on an unannotated parameter |

## What the graph cannot see

`callers` returns three lists. `callers` are edges. `possible` are calls of a method with the same name on a value the source does not type, each with the reason (`order` is a parameter with no annotation; the only method named subtotal is `Order.subtotal`). `gaps` are dynamic calls that may reach the symbol: `getattr(self, op)()` in `Store.apply` (any of `Store`'s 4 methods) and `FORMATS[kind](...)` in `money.render` (`format_price`). Calls on built in values such as `CODES.get` are dropped. On the fixture that leaves 2 untyped and 2 dynamic sites, down from 7 untyped on day 1. `request.get` is listed as a possible caller of `Store.get` although the request is a dict: the graph gives the reason and the model has to read the site.

## Rules

| Rule | Meaning |
| --- | --- |
| G1 | No symbol by that name; close names are suggested |
| G2 | The name matches several symbols; the candidates are listed |
| G3 | `subclasses` asked of something that is not a class |
| T1 | The tool is not available in this mode |
| F1, F2 | No such file; bad regular expression |
| A1 | A name in the answer matches nothing, or several things |

## Results (scripted controls, day 2)

| Question | Graph calls | Graph context tokens | Files calls | Files context tokens |
| --- | --- | --- | --- | --- |
| callers_to_cents | 2 | 1260 | 5 | 2201 |
| impact_connect | 2 | 1356 | 8 | 5138 |
| subclasses_order | 2 | 1180 | 2 | 560 |
| callers_subtotal | 3 | 2109 | 4 | 1515 |

The graph wins where text search needs reads to find the enclosing function, and loses where one grep shows the answer, because graph mode sends twice the tool schemas on every turn. On `callers_subtotal` the graph also needs a read, to confirm the possible caller. Day 1 numbers were 1212, 2102, 1308, 4992, 1132 and 560: the longer `callers` description and the fixture's new lines moved them. A run that trusts the edges alone fails `callers_subtotal`. Live runs with qwen3:4b are pending.
