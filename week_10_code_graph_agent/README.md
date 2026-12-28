# Code Graph Agent (week 10)

An agent that answers questions about a Python repository (who calls this, what is affected if it changes, what inherits from it) through a code graph built with `ast`, compared with the same agent using only `grep` and `read_file`. The graph follows imports under other names, `self` and `super()`, and types values where the source states it (constructor calls, annotations, literals). Every call it still cannot type is reported with a reason, as a possible caller or as a dynamic dispatch gap, instead of guessed. Since day 3 the agent can edit files, and a graph older than the files it rests on is never trusted silently: it is refused or rebuilt. Since day 4 it can be asked for a rename, judged on the repository: the fixture's tests and a fresh index must both be clean. Since day 5 a grep-first agent shows what happens when the graph tools are there and not used, the host can add a hint to a grep that names a known symbol, and every run gets a label from WRONG to CLEAN with the results it never used. Since day 6 the same agents run over 27 generated repositories that vary in size, aliased imports, levels of callers and untyped receivers, with answers from the generator's plan. Since day 7 `report` rebuilds those results from the recorded rows and `--check` reruns every one. Answers to fixture questions are checked against names written by hand.

Prompted by Google's SpannerCG release (2026-12-19), which claims up to 50 percent fewer tokens and 65 percent fewer tool calls for coding agents, and the CodeCompass study (arXiv 2602.20048).

Status: done (2026-12-22 to 2026-12-28). Final results below and in [results/RESULTS.md](results/RESULTS.md); the retro is at the end of decision.md. See [PRD.md](PRD.md) for the plan, [decision.md](decision.md) for the reasoning and [flow.md](flow.md) for the diagram.

## Run it

Needs Python 3.10+ and, for live runs, [Ollama](https://ollama.com) with a model that supports tools.

```bash
cd week_10_code_graph_agent/src
python3 -m code_graph_agent index                       # what the graph holds, and the 4 sites it cannot type
python3 -m code_graph_agent query callers connect --depth 3
python3 -m code_graph_agent query callers Store.get        # an edge, a possible caller and a gap
python3 -m code_graph_agent query references to_cents  # what a rename has to touch
python3 -m code_graph_agent controls                    # 29 scripted runs with their rubric labels, no Ollama
python3 -m code_graph_agent adoption                    # the grep-first agent: files, graph, hints ignored, hints followed
python3 -m code_graph_agent stale                       # the three policies after an edit, and partial rebuilds
python3 -m code_graph_agent seeded --out ../results/seeded_rows.jsonl   # 540 runs over seeded repositories
python3 -m code_graph_agent seeded --show 2             # one generated repository and its three questions
python3 -m code_graph_agent report --check              # rebuild the results from the recorded rows and rerun them
python3 -m code_graph_agent report --check --format markdown --out ../results/RESULTS.md
ollama pull qwen3:4b
python3 -m code_graph_agent run --scenario impact_connect --mode graph
python3 -m code_graph_agent run --scenario impact_connect --mode files
python3 -m code_graph_agent run --scenario callers_after_edit --policy reindex
python3 -m code_graph_agent run --scenario rename_to_cents --mode graph
python3 -m code_graph_agent run --scenario callers_to_cents --mode graph --hints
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
| `callers_after_edit` | Edit `apply_discount` to compute cents itself, then: who calls `to_cents` directly? | nothing for grep; a graph built before the edit still lists `apply_discount` |
| `rename_to_cents` | Rename `to_cents` to `to_cent_amount` everywhere, keep the alias | nothing for grep; `callers` misses the imports, and the tests miss `Order.total` |

## What the graph cannot see

`callers` returns three lists. `callers` are edges. `possible` are calls of a method with the same name on a value the source does not type, each with the reason (`order` is a parameter with no annotation; the only method named subtotal is `Order.subtotal`). `gaps` are dynamic calls that may reach the symbol: `getattr(self, op)()` in `Store.apply` (any of `Store`'s 4 methods) and `FORMATS[kind](...)` in `money.render` (`format_price`). Calls on built in values such as `CODES.get` are dropped. On the fixture that leaves 2 untyped and 2 dynamic sites, down from 7 untyped on day 1. `request.get` is listed as a possible caller of `Store.get` although the request is a dict: the graph gives the reason and the model has to read the site.

## Stale graphs

The graph keeps a hash of each file it was built from. Before a graph query answers, it checks the files the answer rests on: any file for `callers`, `subclasses` and errors, the returned names' files and the modules they import for `find_symbol` and `callees`. Three policies:

| Policy | After the edit to `pricing.py`, `callers to_cents` |
| --- | --- |
| `stale` | the old answer, silently: still lists `apply_discount` (wrong) |
| `refuse` | S1 naming `shop/pricing.py`; the agent reads the files instead |
| `reindex` (default) | rebuilds `pricing.py` and `orders.py`, which imports it, then answers right |

Rebuilding only the edited file is not enough. Renaming `to_cents` and rebuilding `money.py` alone leaves 2 dangling edges; removing `-> Store` from `connect` and rebuilding `db.py` alone keeps `store.put` and `store.get` as edges though they are untyped now. Rebuilding the importers too matches a full rebuild on all three probe edits (2, 5 and 4 of 10 files). A call to a name the repository no longer defines is a `missing` site, so a broken rename shows up instead of crashing the index (it did on day 2).

## Change tasks

`rename_to_cents` is judged on the repository, not on the answer. The edited files must pass every fixture test (run in a scratch folder), and a fresh index must have no `to_cents`, define `to_cent_amount`, keep every caller and have no unresolved site the original did not have. Lines still naming `to_cents` are listed. In graph mode a change task gets `references`: the definition, each import (an alias is marked) and each call, with the text of its line.

| Control | Result | Why |
| --- | --- | --- |
| `graph_rename` | PASS, 7 calls, 2747 context tokens | references, five edits |
| `files_rename` | PASS, 7 calls, 1244 context tokens | one grep shows all five lines |
| `graph_rename_callers_only` | FAIL, ImportError | `callers` lists calls, not imports |
| `files_rename_tests_pass` | FAIL, tests pass | no test calls `Order.total`; the fresh index has a missing site there |
| `rename_ambiguous_edit` | PASS with E2 | the bare name appears twice in `models.py` |

The two checks cover each other: renaming `Order.subtotal` in `models.py` only leaves the index unchanged, since `order.subtotal()` in `apply_discount` was never an edge, and the tests fail with `AttributeError`.

## Adoption and the rubric

CodeCompass saw agents skip the graph tool and search text. `sim.py` writes that habit as code: grep for the name first, read what matched, name the functions around the matching lines, grep again for levels. It follows a hint only when it gets one and is told to. With `--hints` (or `hints=True`) a grep whose pattern writes a symbol the graph knows also returns the symbol, the graph tool to try, what text search may miss, and the call lines the graph lists only as possible.

Every run gets a label. WRONG: the verdict failed. ERRORS: right after a rule the agent could have avoided (S1 is the host's, so it does not count). WASTEFUL: right, with more than 25 percent of result tokens never used by a later call or the answer. CLEAN: the rest. An ignored hint counts as unused.

| Question | Files | Graph tools, no hint | Hint ignored | Hint followed |
| --- | --- | --- | --- | --- |
| callers_to_cents | WRONG 2243 | WRONG 3838 | WRONG 4166 | CLEAN 2142 |
| impact_connect | CLEAN 6478 | CLEAN 9349 | WASTEFUL 10472 | CLEAN 2180 |
| subclasses_order | CLEAN 1111 | CLEAN 2387 | WASTEFUL 2867 | CLEAN 1966 |
| callers_subtotal | CLEAN 1515 | CLEAN 2791 | CLEAN 3043 | CLEAN 3071 |

Numbers are context tokens. Graph tools that are never called cost only schemas. The grep-first agent misses the call through `cents` though it read `pricing.py`, where the only matching line is the import. Followed, the hint fixes that and is cheaper where text hides the answer (an alias, levels of callers), dearer where one grep already shows it.

## Final results (day 7)

`report --check` reads `results/seeded_rows.jsonl`, reruns all 540 rows from their seeds (0 differences) and counts each of the 27 repositories once, since the base shape sits under all four factors.

| Setup | Right | Mean calls | Mean context tokens |
| --- | ---: | ---: | ---: |
| files | 52 of 81 | 5.9 | 3007 |
| graph (graph first) | 65 of 81 | 2.37 | 1643 |
| graph_unused (graph tools never called) | 52 of 81 | 5.9 | 4890 |
| both (hint followed) | 65 of 81 | 3.37 | 2549 |
| both_selective | 65 of 81 | 5.22 | 4251 |

* The graph is never wrong where files are right, and right on 13 that files miss, each in a repository where a direct caller imports the leaf under an alias.
* On the 52 questions both answer right, the graph uses 1860 mean context tokens against 3158 and is cheaper on 49. The 3 exceptions are method questions at untyped share 0.7, where each possible caller's file is read.
* All 16 graph failures are impact questions worded without "through other functions". Wording, not tools, is the largest cause of a wrong answer.
* On the fixture, files are cheaper on three of six questions (subclasses, the untyped receiver, the rename). The SpannerCG claim of about half the tokens holds on the seeded shapes, not everywhere.
* Every number comes from scripted controls or habits written as code. Live runs with qwen3:4b are still pending: the automation's shell has no Ollama.

## Seeded repositories (day 6)

`gen.py` writes a package `app/` from a seed and a shape: a leaf function, levels of callers above it (3, then 2 per level), a class with a method called by 4 functions, and 2 functions per module that call nothing. The answers come from the generator's plan, and the graph agrees with them on every repository. Imports only point down, so every package runs (a test imports and calls every function). Each factor is varied alone around the base (8 modules, alias rate 0.3, depth 2, untyped share 0.3) with seeds 1 to 3, and each factor has its own random stream, so raising the alias rate changes only which imports are aliased.

Setups: `files` (grep-first, file tools only), `graph` (graph-first: one graph call, then the files of possible callers), `graph_unused` (grep-first with graph tools it never calls), `both` (grep-first, hint always on and followed), `both_selective` (hint only where text search misses a line).

| Question kind | files | graph | graph_unused | both | both_selective |
| --- | --- | --- | --- | --- | --- |
| direct callers | 23/36, 2527 | 36/36, 1249 | 23/36, 4211 | 36/36, 2100 | 36/36, 3327 |
| impact | 11/36, 3277 | 14/36, 1268 | 11/36, 5253 | 14/36, 2118 | 14/36, 4220 |
| method callers | 36/36, 3286 | 36/36, 2370 | 36/36, 5298 | 36/36, 3382 | 36/36, 5298 |

Passed runs and mean context tokens. By factor: the alias rate moves files (7, 6 and 3 of 9 right at 0, 0.3 and 0.7) and not the graph (7 of 9 each); size costs files (2608, 3100, 3285 tokens from 4 to 16 modules) and not the graph (about 1600); untyped receivers cost the graph (1268, 1588, 2376) and not files. The graph's 22 failures are all impact questions worded "directly or indirectly through calls" or "counting callers of its callers", which neither habit reads as asking for levels; every setup fails those alike, and widening the cue fixes them. The selective hint is as right as the always on one and dearer at every factor value, so it is not the default. Totals by kind count the base shape's 3 repositories once per factor; `python3 -m code_graph_agent seeded` prints the table per factor value and per wording.

## Rules

| Rule | Meaning |
| --- | --- |
| G1 | No symbol by that name; close names are suggested |
| G2 | The name matches several symbols; the candidates are listed |
| G3 | `subclasses` asked of something that is not a class, or `references` of a module |
| T1 | The tool is not available in this mode |
| F1, F2 | No such file; bad regular expression |
| S1 | The graph is older than a file this answer rests on (policy `refuse`) |
| E1, E2, E3 | `edit_file`: old text not found, found more than once, or the edit leaves invalid Python |
| A1 | A name in the answer matches nothing, or several things |

## Results (scripted controls, days 1 to 4; unchanged on days 5 to 7)

| Question | Graph calls | Graph context tokens | Files calls | Files context tokens |
| --- | --- | --- | --- | --- |
| callers_to_cents | 2 | 1260 | 5 | 2201 |
| impact_connect | 2 | 1356 | 8 | 5138 |
| subclasses_order | 2 | 1180 | 2 | 560 |
| callers_subtotal | 3 | 2109 | 4 | 1515 |
| callers_after_edit (reindex) | 3 | 2110 | 5 | 2238 |
| rename_to_cents | 7 | 2747 | 7 | 1244 |

The graph wins where text search needs reads to find the enclosing function, and loses where one grep shows the answer, because graph mode sends twice the tool schemas on every turn. On `callers_subtotal` the graph also needs a read, to confirm the possible caller. Day 1 numbers were 1212, 2102, 1308, 4992, 1132 and 560: the longer `callers` description and the fixture's new lines moved them. A run that trusts the edges alone fails `callers_subtotal`. After an edit, `reindex` is slightly cheaper than files, `refuse` costs the most (6 calls, 4712 context tokens, since the agent falls back to reading), and `stale` is wrong. Runs without an edit have no `edit_file` tool, so the first four rows keep their day 2 numbers. On the rename files cost less than half: one grep shows every line to change, so three of six questions now favour files. Live runs with qwen3:4b are pending.
