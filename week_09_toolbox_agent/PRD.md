# PRD: Toolbox Agent (week 09)

## Problem

Agents now face catalogs too large to put in a prompt, so tools are loaded on demand: the model searches, the host loads the hits. Search ranks by how well a description matches the words, and that is not the same as being able to finish. A search for "refund a charge" finds the refund tool and misses the approval it needs, the lookup that supplies the charge id, and the read that shows the refund settled. "Dependency-Complete Tool Discovery for Enterprise AI Agents" ([arXiv 2612.01375](https://arxiv.org/abs/2612.01375), submitted 2026-12-02) names this gap: retrieval finds the operation but omits its prerequisites or its completion evidence. Its measured gain on revised goals is small (19/24 vs 18/24 with Qwen3-32B, 6/24 for both with Llama 3.1 70B), so whether it helps a 4B local model is an open question. "RATED" ([arXiv 2610.13889](https://arxiv.org/pdf/2610.13889v1)) adds the other half: retrieval also ignores whether a tool is working right now.

## Goal

An operations agent on a local Ollama model whose tool search returns a set of tools a task can be finished with, or says what is missing. Measure task success, searches and schema tokens against the same agent with top hits only and with every tool loaded.

## Scope

* In: a typed catalog, deterministic search, dependency closure, a cap on loaded tools, simulated services that only accept ids they issued, verdicts from the services' record, scripted controls, CLI, quiz through Ollama.
* Out: real services, embedding models (lexical ranking keeps runs exact and free), learned rankers, a real MCP connection.

## Success criteria

* Every bundle the search loads can be run in its listed order, and a bundle that cannot be completed is refused with the missing type named.
* The same calls finish with closure search and fail with top hits only, so the search makes the difference.
* Closure costs fewer schema tokens than loading every tool; what it costs against top hits is reported either way.
* Tests and `quiz/quiz_model.py --fake` run without Ollama.

## Milestones

- [x] **Day 1 (2026-12-15): typed catalog and closure search.** 46 tools with typed parameters and products (D3), BM25 ranking (D4), closure rules C1 to C6 (D5, D6), top hits and all tools baselines, the `duplicate_refund` scenario judged from the world's record (D7), schema token cost (D8), 12 scripted controls (D9), CLI `catalog`, `search`, `controls`, `run`, quiz_model with 16 fake checks.
- [x] **Day 2 (2026-12-16): reads must not drag in writes.** Searching "read the status of a refund" loaded the tool that creates refunds, because only it issued a `refund_id`. Four lookup tools (D10), rule C7 for when a write may act as a producer (D11), a `read_only` search flag (D13), the `invoice_due` question scenario (D12), day 1 rules kept as a baseline, 7 new controls (19). Reads whose bundle holds a write: 8 of 27 on day 1, 5 of 31 with the lookups alone, 0 with C7.
- [x] **Day 3 (2026-12-17): tool health.** Seeded outages (D15), a second route to a `charge_id` (D16), H1 takes a working producer when there are two and H2 refuses by name when there is none, from call counts of this run (D17, D18), 5 new controls (24), a simulated agent that reacts to the host and an `outages` sweep (D19). Over 129 seeds that hit the refund: 264 failed calls with health, 451 without. Passes are 67 and 69: H1 wins 10 runs, stopping early at H2 loses 12.
- [x] **Day 4 (2026-12-18): catalog changes under the agent.** A versioned catalog that changes between two calls (rename, new required parameter, removal, new description), a diff that works out renames from the contract (D20), K1 rebuilds only the touched bundles and only for what is left to do (D21), K2 names what cannot be rebuilt (D22), K3 holds back calls made from an old schema, 6 new controls (30), a `drift` grid of 120 changes (D23). Rebuilding and only refreshing both pass 107, an old catalog passes 60. Rebuilding has 21 refused calls against 58, and 1 refund that is never confirmed against 5.
- [x] **Day 5 (2026-12-19): two more scenarios and a rubric.** `lost_parcel` is a row of lookups in which the wrong parcel can be reported (D24). `book_meeting` needs the slot list twice, while the bundle names each tool once (D25). Six labels per run from `STRAY` to `CLEAN` (D26), with extra searches and the tokens spent on tools that were never called (D27), and an approval that led to nothing now counts as a stray write (D28). 10 new controls (40), `rubric` command. Over four scenarios, tools never called take 24 to 43 percent of the schema tokens with top hits and 87 to 93 percent with every tool loaded.
- [x] **Day 6 (2026-12-20): eval over seeded variants.** A seed fixes the scenario, the order of the search wordings, the catalog size (51, 101 or 201 tools, D29) and the cap (6, 8 or 12). Search results now count as cost too (D30). Top 1 joined the baselines because top 3 turned out to be a weak one (D31). `eval` command with `--record` and `--live`. Over 200 seeds closure passes 185, top 1 also 185, top 3 101, all tools 200. Against top 1 the gain of closure is 1.5 searches instead of 5.2 and no unconfirmed write instead of 10, at about the same tokens. Every loss is the cap: the host never unloads what a wrong hit brought (D32).
- [x] **Day 7 (2026-12-21): close out.** `report` rebuilds the results from recorded rows as text, Markdown or JSON (D33), `--check` compares each row's variant with its seed and reruns the 800 simulated rows, 0 differences (D34), `results/RESULTS.md` built from `results/sim_eval.jsonl` and checked by the tests. The per scenario table shows that closure and top 1 tie on different seeds: 14 seeds pass on one stack only, closure loses 6 refunds and wins 6 parcels and meetings (D35). README results, retro, project closed.
