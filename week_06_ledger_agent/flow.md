# Flow: Ledger Agent

```mermaid
flowchart TD
    S[Scenario: brief, starting files, requirements with checks] --> W[Workspace copy]
    S --> P[System prompt: brief + requirement sentences, same in both modes]
    P --> M{Model turn}
    M -- no tool call --> N[Nudge, costs a turn] --> M
    M -- list_files / read_file / write_file --> T[Tool on the workspace<br/>bad paths refused]
    T --> M
    M -- finish --> H{Mode}
    H -- prompt --> A[Accepted]
    H -- ledger --> L[Ledger.check_all on the host<br/>one round, evidence per requirement]
    L -- all met --> A
    L -- some failed, rounds left --> R[Rejection: failing ids, rule text, evidence] --> M
    L -- some failed, no rounds left --> X[Rejected]
    M -- max_turns --> X2[max_turns]
    A --> V[Fresh acceptance ledger on the final workspace]
    X --> V
    X2 --> V
    V --> D{Verdict}
    D -- accepted and all met --> PASS
    D -- accepted but a check fails --> FA[FAIL: false accept]
    D -- not accepted --> FAIL
```

## How it works

1. A scenario gives the brief, the starting files and the requirements. Each requirement is a sentence plus a check (`checks.py`) that the host runs on the workspace.
2. The worker sees the brief and the requirement sentences and works through four tools. Paths outside the workspace are refused and counted.
3. On `finish`, the supervisor decides. In **prompt** mode it accepts. In **ledger** mode it runs every check (one round). If any fails, the worker reads which ids failed and why, and continues; after `max_rounds` rounds the run ends `rejected`.
4. The verdict does not trust the supervisor: a fresh acceptance ledger checks the final files. Accepted work that fails a check is a **false accept**, the failure prompt only supervision lets through.
5. Requirements without a check are shown as `unenforced` and never count as met (used from day 2 when the model drafts the ledger).
