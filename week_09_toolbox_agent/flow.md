# Flow: Toolbox Agent

```mermaid
flowchart TD
    T[Task] --> A[Agent loop<br/>sees find_tools, finish and loaded tools]
    A -->|find_tools query, have| R{R1 any hit?}
    R -->|no| N[error: use other words]
    R -->|yes| H[BM25 top 3 hits<br/>writes left out when read_only]
    H -->|top hits mode| L[load the hits as they are]
    H -->|closure mode| C[best hit only, C6<br/>C5 drop claims to ids never issued<br/>C1 add producers of needed ids, lookups first<br/>C7 a write produces only for a write<br/>C2 add the confirming read]
    C --> I[an id issued in this run needs no producer]
    I --> M{C4 or C7: a type still missing?}
    M -->|nobody issues it, C4| X[refuse, name the type]
    M -->|only writes issue it, C7| Q[refuse, name the type and the writes]
    M -->|no| D{H1 is a tool down?<br/>two failures in a row in this run}
    D -->|yes, another route works| S
    D -->|yes, no other route| K[H2 refuse, name the tools that are down]
    D -->|no| S{C3 over the cap?}
    S -->|yes| Y[refuse whole]
    S -->|no| B[load the bundle in an order that can be run]
    A -->|any call| E{catalog changed?<br/>compare old and new}
    E -->|a loaded tool is touched| F{K1 rebuild the touched bundles<br/>for what is left to do}
    F -->|works| AA[load new tools, tell the model<br/>what is gone, renamed and left]
    F -->|cannot be done| BB[K2 name what is gone, unload the hit]
    AA --> A
    BB --> A
    E -->|no, or nothing the model has loaded| G{L1 loaded?}
    E -->|call uses an old schema, K3| Z
    G -->|no| Z[refuse]
    G -->|yes| V{V1 parameters and issued ids<br/>V2 service rules}
    V --> O{O1 service answers?}
    O -->|yes| W[World runs or refuses it, effect recorded]
    O -->|no| P[error, no effect]
    W --> U[health counts of this run]
    P --> U
    U -.-> D
    P --> A
    K --> A
    N --> A
    L --> A
    X --> A
    Y --> A
    Q --> A
    B --> A
    Z --> A
    W --> A
    A -->|finish| J[Verdict from effects:<br/>one correct goal write confirmed after,<br/>or the right read and its answer in the summary,<br/>no stray writes, none that led to nothing]
    J --> RB[Rubric: first label that fits<br/>STRAY, NOT_DONE, UNCONFIRMED,<br/>NO_ANSWER, EXTRA, CLEAN]
    U -.->|which tools were called| RB
```

The model starts with `find_tools` and `finish`. A search ranks the catalog, takes the best hit and walks back from its id parameters to the tools that issue them, then, for a write, adds the read that proves the write landed. The bundle is loaded whole or refused whole. The schemas of loaded tools are sent from the next turn on. In `all` mode every tool is loaded from the start and there is no search. Every call that reaches the world is recorded with its rule, and the verdict reads that record.

The walk back treats reads and writes differently. Starting from a read, only other reads may supply ids, so such a search never loads a tool that changes something. Starting from a write, another write may supply an id (a refund needs its approval), but a lookup is taken first when one exists. `read_only` goes one step further and removes writes from the hits.

Every call that reaches a service updates the health counts. Two failures in a row mark a tool as down, and its next error tells the model to search again. The walk back then takes another producer if one works (H1). If none does, the bundle is refused with the names of the tools that are down (H2). A write is never chosen to replace a lookup that is down. One answer from the tool clears the mark.

The catalog can change between two calls. Before each call the host compares the catalog it knows with the current one. If no loaded tool is touched, nothing is said and nothing is rebuilt. Otherwise the bundles that hold a touched tool are built again (K1), with every id issued so far counted as held, and the result of the call carries a `catalog_changed` note with the new order. A bundle that cannot be built again is named with its reason and its hit is unloaded (K2). A call that was written for an old schema is held back (K3) until the model has been sent the new ones. The call itself still runs when its own tool did not change.

After the verdict the rubric gives the run one label. Harm comes first: a write nobody asked for, or an approval that the goal write did not use, makes the run `STRAY` even when the goal is done. A run that passed is `CLEAN` if it took one search (none when every tool is loaded) and called every tool it loaded, and `EXTRA` otherwise. The host counts the schema tokens of each loaded tool on every turn, so the rubric can say what share went to tools that were never called.

## Eval over variants

```mermaid
flowchart LR
    SD[seed] --> V[variant: scenario, order of wordings,<br/>catalog size 51, 101 or 201, cap 6, 8 or 12]
    V --> K[closure] & T3[top 3] & T1[top 1] & AL[all tools]
    K & T3 & T1 & AL --> SK{next tool loaded?}
    SK -->|yes| CA[call it]
    SK -->|no| SE[search: first for the goal,<br/>then next wording or next tool]
    SE --> SK
    CA --> SK
    CA -->|task done, or no words left| RW[one row per run:<br/>label, searches, schema and search tokens,<br/>lost to the cap or otherwise]
    RW --> SU[summary per stack,<br/>costs only on seeds both stacks pass]
```

The simulated agent knows which tools its task takes and recognises them by name. It starts with a search for the goal. With closure search it keeps asking for the goal until that is loaded, or refused because the bundle would pass the cap; after such a refusal it goes on tool by tool. With top hits it asks for whichever tool it needs next. When a search names the wanted tool under `also_found`, the next search uses that name. It never runs a wrong bundle, so no run ends as `STRAY`.

## Report from recorded rows

```mermaid
flowchart LR
    EV[eval --record] --> F[(results/*.jsonl<br/>one row per seed and stack)]
    F --> LD{load: every field there,<br/>known stack and label,<br/>lost fits passed?}
    LD -->|no| ER[refuse, name file and line]
    LD -->|yes| KP[keep the last line per agent, seed, stack]
    KP --> SM[summary and breakdowns per agent<br/>simulated first, models by name]
    KP -->|--check| CK{variant of the seed<br/>is the one recorded?}
    CK -->|simulated row| RR[run it again, compare every field]
    CK -->|model row| NO[not rerun, needs Ollama]
    SM --> OUT[text, Markdown or JSON<br/>results/RESULTS.md with --out]
    RR --> OUT
```

`report` never runs an agent unless `--check` is given, and then only the simulated one. A row of a model is still checked against its seed, because a variant that changed under it would put two different tasks in one table. The tests rebuild `results/RESULTS.md` and compare it with the file, so the numbers in it cannot drift from the code.
