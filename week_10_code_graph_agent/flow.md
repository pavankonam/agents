# Flow: Code Graph Agent

```mermaid
flowchart TD
    R[fixture repository<br/>10 Python files that run] --> IX[ast index<br/>definitions and imports first<br/>then calls, instantiations, bases]
    IX --> TY[types the source states, D9<br/>constructor calls, return and parameter annotations,<br/>literals, globals, self attributes, unions]
    TY -->|target follows from the source| E[edges with path:line]
    TY -->|receiver is a built in value| B[dropped and counted, like len]
    TY -->|receiver has no stated type| U[untyped site with a reason]
    TY -->|getattr or a handler table| DY[dynamic site with what it may reach]
    TY -->|names what a repo module does not define, D15| MI[missing site]
    IX --> H[hash of each file, D13]
    A -->|edit_file, E1 E2 E3, D16| ED[edited files in memory]
    ED --> ST{graph query: do the files<br/>the answer rests on match the hashes?}
    H --> ST
    ST -->|yes| S
    ST -->|no, policy stale| S
    ST -->|no, policy refuse| S1[S1 with the stale files]
    S1 --> A
    ST -->|no, policy reindex, D14| RX[rebuild the edited files and their importers]
    RX --> S
    Q[question] --> A[agent loop<br/>graph mode: graph and file tools<br/>files mode: file tools only]
    A -->|find_symbol, callers, callees, subclasses| S{symbol lookup<br/>exact name or unique dotted suffix}
    S -->|none, G1| G1[error with close names]
    S -->|several, G2| G2[error with candidates]
    S -->|one| W[walk edges up to depth 5]
    E --> W
    W --> O[names with sites and depth]
    U -.->|same method name, D10| O2[possible callers with the reason]
    DY -.->|targets include the symbol or are unknown| O3[gaps]
    O --> A
    O2 -->|only for levels that were followed, D11| A
    O3 --> A
    G1 --> A
    G2 --> A
    A -->|list_files, grep, read_file| F[file text with line numbers]
    F --> A
    A -->|graph tool in files mode, T1| T1[error, tool not available]
    T1 --> A
    A -->|finish answer| V{verdict against the hand written set<br/>A1 unknown or ambiguous name}
    V --> P[PASS only with nothing missing, extra or unknown<br/>and, for an edit question, the file as the edit makes it]
    A -.->|every turn| C[context tokens: schemas and every earlier result]
    IX --> IS[import sites, D17]
    A -->|references, change tasks only| RF[definition, imports with alias, calls,<br/>each with its line's text]
    IS --> RF
    E --> RF
    RF --> A
    A -->|finish on a change task| CV{repository verdict, D18<br/>fixture tests in a scratch folder<br/>fresh index: old name gone, new defined,<br/>no lost caller, no new unresolved site}
    CV --> P2[PASS only if all hold; the names given are reported]
    F -->|grep pattern names a known symbol, hints on, D20| HI[hint: symbol, tools to try,<br/>what text search misses,<br/>lines the graph lists only as possible]
    HI --> A
    P --> RB{rubric, D21}
    P2 --> RB
    RB --> L[WRONG, ERRORS, WASTEFUL or CLEAN<br/>with each result never used and an ignored hint]
    SD[seed and shape, D23 D26<br/>modules, alias rate, depth, untyped share] --> GN[generator: package app/ that runs<br/>and the answers from its plan]
    GN -->|files| IX
    GN -->|question in one of three wordings, D24| Q
    GN -->|expected names| V
    HI -.->|selective: only symbols with a line text search misses, D25| A
    L --> EV[seeded table, D27<br/>files, graph, graph_unused, both, both_selective<br/>per factor value and per wording]
    EV -->|seeded --out| RW[results/seeded_rows.jsonl<br/>one row per factor, value, seed, kind, setup]
    RW --> RP[report, D28<br/>rows checked on load, a later line replaces an earlier one<br/>each repository counted once]
    RP -->|--check, D29| CK{regenerate from seed and shape<br/>same counts, same wording,<br/>rerun equal field by field,<br/>no grid point without a row?}
    CK -->|yes| RS[results/RESULTS.md, D30]
    CK -->|no| DF[differences listed, exit 1]
```

The index is built once per run from the files. Names are resolved only through what the source states, so `cents(...)` in `pricing.py` is an edge to `shop.money.to_cents`, and since day 2 `store.put(...)` is an edge too, because `store = db.connect()` and `connect() -> Store`. What the source does not type is kept: `order.subtotal()` on an unannotated parameter is a possible caller of `Order.subtotal` with its reason, and `FORMATS[kind](...)` is a gap that may reach `format_price`. Neither is followed as an edge; the model is told to read the site. The model sees the same errors and notes a person would. The verdict never asks the graph: it compares the answer with names written by hand.

Since day 3 the model can edit files. The graph keeps the hash of every file it was built from, and each graph query first checks the files its answer rests on: any file for `callers`, `subclasses` and errors, the returned names' files and their imports for `find_symbol` and `callees`. With the `stale` policy the old answer comes back silently (after the edit to `pricing.py` it still says `apply_discount` calls `to_cents`), `refuse` returns S1 and the model reads the files, `reindex` rebuilds `pricing.py` and `orders.py`, which imports it, and answers from the new text. Rebuilding only the edited file is shown to miss a rename and a removed annotation, which is why the importers are rebuilt too.

Since day 5 a run can be graded and the host can nudge. With hints on, a grep whose pattern writes a symbol the graph knows comes back with a hint: the symbol, the graph tool to try, and what the text search may miss (the `cents` alias, `GiftOrder` through `RushOrder`). The grep-first agent in `sim.py` is a fixed habit written as code: it always greps first, reads what matched, and follows a hint only if it is given one and told to. Every run then gets a label: WRONG if the verdict failed, ERRORS if right after an avoidable rule, WASTEFUL if more than a quarter of its result tokens were never used later, CLEAN otherwise.

Since day 4 the agent can be asked for a change. For a rename it gets `references`, which lists the definition, every import (an alias is marked) and every call with the text of its line, so each line can go straight into `edit_file`. A call made through an alias, `cents(...)` in `pricing.py`, keeps its text; only the import changes. The verdict does not read the answer: it runs the fixture's tests on the edited files and builds a fresh index, and passes only if both are clean. Each catches what the other misses: no test calls `Order.total`, so a missed call there passes the tests and shows up as a `missing` site, while a method renamed behind an untyped receiver leaves the index unchanged and fails the tests.

Since day 6 the same loop runs over generated repositories. A seed and a shape (number of modules, share of aliased imports, levels of callers, share of untyped receivers) give a small package that runs and, from the generator's own plan, the answers to three questions: direct callers of the leaf, everything that reaches it, and callers of the one method. Each question comes in one of three wordings chosen by the seed. Five setups answer each one: the grep-first agent with files only, a graph-first agent, the grep-first agent with graph tools it never calls, and with hints followed, always or only where text search misses a line. Each factor is varied alone around a base shape, and its own random stream keeps the rest of the repository fixed, so a row of the table reads as the effect of that one factor.

Since day 7 the recorded rows are the source of the results. `report` loads them, refuses a row it cannot trust and names its line, and builds the tables without running anything, counting each repository once. `--check` regenerates the repository behind every row, compares what the generator puts in and which wording the seed picks, reruns the setup and compares every field, and lists any grid point that has no row. `results/RESULTS.md` is that checked report, and a test keeps it equal to a fresh one.
