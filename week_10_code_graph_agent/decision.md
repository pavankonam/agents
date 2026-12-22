# Decisions: Code Graph Agent

Append only. Each entry has the decision, the reason and what else was considered.

## Day 1 (2026-12-22)

**D1. Topic: code graphs for agents, and what they miss.** Google released SpannerCG on 2026-12-19 with claims of up to 50 percent fewer tokens and 65 percent fewer tool calls, measured internally and with savings that depend on the code. The CodeCompass study (arXiv 2602.20048) gives the other side: a large gain on hidden dependencies, a loss on plain structural tasks, and agents that skip the tool. A small local model on a small repository can measure both sides exactly. Considered: a small supervisor model that gates a larger agent's tool calls (Argus, arXiv 2612.30197, 2026-12-18), close to weeks 01 and 08; hooks that block a tool call until edited files pass a check (Agent Plugins 1.1, 2026-12-17), close to week 06.

**D2. Standard library only, `llm.py` copied from week 09.** Each week stays runnable on its own. The model is set by `CODEGRAPH_MODEL`, default `qwen3:4b`.

**D3. A fixture repository that runs.** Ten files of a small shop under `fixture/`, with its own test that passes (`test_fixture_repository_passes_its_own_test`). Questions about code that does not run would let the index get away with cases a real program would reject. Each question is built around one thing text search hides: an import under another name (`to_cents as cents`), callers three levels up across four files, a subclass of a subclass. Considered: indexing a real open source package, whose answers nobody here has checked by hand.

**D4. Resolve only what the source states, keep the rest.** A call is an edge when its target follows from definitions in the module, imports (aliases and relative levels), `self.method()` or `super().method()` along the bases. `store.put` on a local variable is not typed on day 1, so it is kept as an unresolved site with its text and line, and `callers` of a method says how many unresolved sites use the same name. Guessing by method name would add `Store.put` callers that are right here and wrong in any repo with two `put` methods. Builtins (`len`, `sum`) are dropped. Considered: matching by method name with a confidence score, left for day 2 as possible callers with a reason.

**D5. Answers written by hand, compared as sets.** The expected names in `scenario.py` were worked out by reading the fixture, and a test checks the graph against them, so a bug in the index shows up as a disagreement and not as a pass. The verdict maps each given name to a symbol by exact name or a unique dotted suffix (`Order.total` is `shop.models.Order.total`, never `RushOrder.total`); a name that matches nothing or several things is A1. A run passes only with no missing, no extra and no unknown name, and a call to `finish`.

**D6. Cost is context tokens summed over turns.** Every turn sends the tool schemas and every earlier tool result again, at four characters per token, so a big result early costs more than one late. Tool results once and call counts are reported too. Graph mode sends 8 schemas (554 tokens) against 4 (259) for files, which is why one grep of class lines beats the graph on the subclass question (560 vs 1132). That result stays in the README: SpannerCG's savings "varied", and this is one way they vary.

**D7. Graph tools return the site, and errors that help.** `callers` and `callees` give each name with `path:line` and its depth, follow up to 5 levels, and treat a bad depth as 1. An unknown symbol (G1) gets close names, an ambiguous one (G2) lists the candidates, `subclasses` of a function is G3. Graph mode also keeps the file tools, since reading code is still needed for questions the graph does not cover. Considered: one `impact` tool for blast radius; `callers` with depth does the same and keeps the tool list short.

**D8. Controls declare outcome and exact rules.** 14 controls replay fixed calls through the real loop: a graph and a files reference per question, three wrong answers a hurried agent would give (grep for the name only, depth 1 for impact, a narrow pattern for subclasses), and one each for G1, G2, T1, A1 and a run that never finishes.
