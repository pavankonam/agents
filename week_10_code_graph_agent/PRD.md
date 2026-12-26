# PRD: Code Graph Agent (week 10)

## Problem

Coding agents answer structural questions (who calls this, what breaks if I change it, what inherits from it) by searching text and reading files. That costs many calls and tokens, and text search misses what the words hide: an import under another name, a caller two levels up, a subclass of a subclass. On 2026-12-19 Google open sourced SpannerCG, a code graph indexer exposed to agents as an MCP tool ([Google Cloud blog](https://cloud.google.com/blog/products/databases/cut-ai-coding-agent-token-costs-with-code-graphs-on-spanner)), reporting up to 50 percent fewer tokens and up to 65 percent fewer tool calls in internal A/B tests, with savings that "varied based on codebase structure". The CodeCompass study ([arXiv 2602.20048](https://arxiv.org/abs/2602.20048)) found a graph tool lifts hidden dependency tasks from 76 to 99 percent, but did worse on plain structural tasks, and agents often skipped the tool. Neither says what the graph cannot see, or what happens when it is stale.

## Goal

An agent on a local Ollama model that answers questions about a Python repository through graph tools that state their own blind spots, compared with the same agent on file tools only. Measure accuracy, tool calls and context tokens on questions whose answers were written by hand.

## Scope

* In: a small fixture repository that runs, an `ast` indexer (modules, classes, functions, methods; calls, instantiations, inheritance), graph and file tools, hand written answers, verdicts by set comparison, scripted controls, CLI, quiz through Ollama.
* Out: other languages, compiler verified references (SCIP), a database, a real MCP server, embeddings.

## Success criteria

* The graph agrees with every hand written answer, and every call the index cannot resolve is kept and reported, never guessed.
* The same question is answered right with fewer calls through the graph where text search needs many reads, and the cases where files are cheaper are reported too.
* A stale graph is never trusted silently once edits are possible.
* Tests and `quiz/quiz_model.py --fake` run without Ollama.

## Milestones

- [x] **Day 1 (2026-12-22): fixture, index, tools, three questions.** A ten file fixture shop that passes its own test (D3), an `ast` indexer that follows imports with aliases and relative levels, `self` and `super()`, and keeps 7 untyped call sites as unresolved (D4), graph tools `find_symbol`, `callers`, `callees`, `subclasses` and file tools `list_files`, `grep`, `read_file` (D7), three questions with hand written answers (D5), cost as context tokens over turns (D6), 14 scripted controls (D8), CLI `index`, `query`, `controls`, `run`, quiz_model with 20 fake checks. Graph against files: 1212 vs 2102 context tokens for direct callers, 1308 vs 4992 for three levels, 1132 vs 560 for subclasses.
- [x] **Day 2 (2026-12-23): what the graph cannot see.** Type local variables where the source says so (a constructor call, a return annotation), report the rest as possible callers with a reason, name dynamic dispatch (`getattr`, handler tables) as gaps, and add a question whose answer sits behind an untyped receiver. Done: locals, globals and class attributes typed from constructor calls, return and parameter annotations and literals, unioned over every binding (D9); `connect() -> Store` in the fixture turns `store.put` and `store.get` into edges, 3 calls on built in values are dropped, 4 sites are left (2 untyped, 2 dynamic); `callers` lists `possible` callers and `gaps` with a reason and what a gap may reach (D10, D11); question `callers_subtotal`, where the edges alone miss `apply_discount`, 3 new controls (17). Files are cheaper on it: 1515 vs 2109 context tokens (D12).
- [x] **Day 3 (2026-12-24): stale graphs.** An edit tool, a graph stamped with each file's hash, and three policies when a query touches an edited file: answer from the old graph, refuse, or reindex only that file. A question asked after an edit. Done: hashes per file and a check of only the files an answer rests on (D13); policies `stale`, `refuse` (S1) and `reindex`, where reindex rebuilds the edited files and their importers, because the edited file alone misses a rename (2 dangling edges) and a removed annotation (2 edges that should be untyped), while with importers three probe edits equal a full rebuild (D14); `missing` sites for names a repository module does not define, after the rename probe crashed the indexer (D15); `edit_file` with E1 to E3 and question `callers_after_edit`, checked on the file and the answer, 6 new controls (23): reindex 2110 context tokens, files 2238, refuse 4712, stale fails (D16).
- [x] **Day 4 (2026-12-26, planned 12-25): change tasks.** Rename a function and update every caller. Verdict from the fixture: its test passes, a fresh index has no call to the old name and no new unresolved site. Done: import sites kept in the graph and a `references` tool for change tasks with the definition, imports (alias marked) and calls, each with its line's text (D17); `rename_to_cents` judged on the repository: fixture tests in a scratch folder, old name gone, new defined, no lost caller, no new unresolved site, leftover text listed (D18); 5 controls (28): graph 7 calls 2747 context tokens, files 7 calls 1244, `callers` alone leaves both imports (ImportError), missing `Order.total` passes the tests and fails the index check, E2 on an ambiguous edit (D19).
- [ ] **Day 5 (2026-12-27): adoption and a rubric.** A simulated agent that prefers grep (the CodeCompass finding), a host hint when a grep pattern is a known symbol, and labels per run from WRONG to CLEAN with tokens spent on results never used.
- [ ] **Day 6 (2026-12-28): eval over seeded repositories.** Generated fixtures varying size, alias rate, call depth and untyped share, question wording by seed, graph against files against both.
- [ ] **Day 7 (2026-12-29): close out.** `report` rebuilt from recorded rows with a `--check` rerun, results table, README results, retro, project closed.
