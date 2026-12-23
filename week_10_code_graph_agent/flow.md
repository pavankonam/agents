# Flow: Code Graph Agent

```mermaid
flowchart TD
    R[fixture repository<br/>10 Python files that run] --> IX[ast index<br/>definitions and imports first<br/>then calls, instantiations, bases]
    IX --> TY[types the source states, D9<br/>constructor calls, return and parameter annotations,<br/>literals, globals, self attributes, unions]
    TY -->|target follows from the source| E[edges with path:line]
    TY -->|receiver is a built in value| B[dropped and counted, like len]
    TY -->|receiver has no stated type| U[untyped site with a reason]
    TY -->|getattr or a handler table| DY[dynamic site with what it may reach]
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
    V --> P[PASS only with nothing missing, extra or unknown]
    A -.->|every turn| C[context tokens: schemas and every earlier result]
```

The index is built once per run from the files. Names are resolved only through what the source states, so `cents(...)` in `pricing.py` is an edge to `shop.money.to_cents`, and since day 2 `store.put(...)` is an edge too, because `store = db.connect()` and `connect() -> Store`. What the source does not type is kept: `order.subtotal()` on an unannotated parameter is a possible caller of `Order.subtotal` with its reason, and `FORMATS[kind](...)` is a gap that may reach `format_price`. Neither is followed as an edge; the model is told to read the site. The model sees the same errors and notes a person would. The verdict never asks the graph: it compares the answer with names written by hand.
