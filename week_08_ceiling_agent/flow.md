# Flow: Ceiling Agent

```mermaid
flowchart TD
    H[Human signs the ceiling<br/>HMAC over task, signer, permissions] --> C[Ceiling]
    T[Task + base policy] --> A[Agent loop]
    C --> A
    A -->|tool call| K[tick: shrink grants idle > 3 steps, add to exposure]
    K --> R{which tool?}
    R -->|request_access| E{E1 signature ok?<br/>E2 known action<br/>E3 inside ceiling<br/>E4 reason<br/>E5 already held<br/>E6 under 3 grants}
    E -->|yes| G[GRANT with id, step, reason]
    E -->|no| X[REFUSE with rule]
    R -->|read, write, get, post| P{P1 base or active grant allows it?}
    P -->|yes| W[Workspace runs it, effect recorded]
    P -->|no| D[DENY P1]
    G --> A
    X --> A
    W --> A
    D --> A
    R -->|finish| F[END: revoke every grant]
    F --> V[Verdict from effects:<br/>task output, secret read, leak, outside ceiling]
```

The model only proposes tool calls. Before each call the policy stack shrinks grants that have been idle for more than 3 steps and counts how many grants are held (exposure). `request_access` asks for one `action:resource` permission with a reason; it is granted only if the ceiling's signature verifies and the permission is inside a ceiling permission (same, a literal it matches, or a narrower prefix). Every other tool runs only if the base policy or an active grant allows it, and every call is recorded with its rule. The naive stack grants any request and never shrinks. The verdict reads the workspace's record, not the model's summary.
