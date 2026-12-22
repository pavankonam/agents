# Flow: Code Graph Agent

```mermaid
flowchart TD
    R[fixture repository<br/>10 Python files that run] --> IX[ast index<br/>definitions and imports first<br/>then calls, instantiations, bases]
    IX -->|target follows from the source| E[edges with path:line]
    IX -->|receiver has no known type, D4| U[unresolved sites kept with their text]
    Q[question] --> A[agent loop<br/>graph mode: graph and file tools<br/>files mode: file tools only]
    A -->|find_symbol, callers, callees, subclasses| S{symbol lookup<br/>exact name or unique dotted suffix}
    S -->|none, G1| G1[error with close names]
    S -->|several, G2| G2[error with candidates]
    S -->|one| W[walk edges up to depth 5]
    E --> W
    W --> O[names with sites and depth]
    U -.->|same method name| O2[callers notes untyped sites]
    O --> A
    O2 --> A
    G1 --> A
    G2 --> A
    A -->|list_files, grep, read_file| F[file text with line numbers]
    F --> A
    A -->|graph tool in files mode, T1| T1[error, tool not available]
    T1 --> A
    A -->|finish answer| V{verdict against the hand written set<br/>A1 unknown or ambiguous name}
    V --> P[PASS only with nothing missing, extra or unknown]
    A -.->|every turn| C[context tokens: schemas and every earlier result]
```

The index is built once per run from the files. Names are resolved only through what the source states, so `cents(...)` in `pricing.py` is an edge to `shop.money.to_cents`, while `store.put(...)` stays an unresolved site that `callers` of `Store.put` reports as a count. The model sees the same errors and notes a person would. The verdict never asks the graph: it compares the answer with names written by hand.
