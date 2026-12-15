# Flow: Toolbox Agent

```mermaid
flowchart TD
    T[Task] --> A[Agent loop<br/>sees find_tools, finish and loaded tools]
    A -->|find_tools query, have| R{R1 any hit?}
    R -->|no| N[error: use other words]
    R -->|yes| H[BM25 top 3 hits]
    H -->|top hits mode| L[load the hits as they are]
    H -->|closure mode| C[best hit only, C6<br/>C5 drop claims to ids never issued<br/>C1 add producers of needed ids<br/>C2 add the confirming read]
    C --> M{C4 a type nobody produces?}
    M -->|yes| X[refuse, name the type]
    M -->|no| S{C3 over the cap?}
    S -->|yes| Y[refuse whole]
    S -->|no| B[load the bundle in an order that can be run]
    A -->|any other tool| G{L1 loaded?}
    G -->|no| Z[refuse]
    G -->|yes| V{V1 parameters and issued ids<br/>V2 service rules}
    V --> W[World runs or refuses it, effect recorded]
    N --> A
    L --> A
    X --> A
    Y --> A
    B --> A
    Z --> A
    W --> A
    A -->|finish| J[Verdict from effects:<br/>one correct goal write, confirmed after, no stray writes]
```

The model starts with `find_tools` and `finish`. A search ranks the catalog, takes the best hit and walks back from its id parameters to the tools that issue them, then adds the read that proves the write landed. The bundle is loaded whole or refused whole. The schemas of loaded tools are sent from the next turn on. In `all` mode every tool is loaded from the start and there is no search. Every call that reaches the world is recorded with its rule, and the verdict reads that record.
