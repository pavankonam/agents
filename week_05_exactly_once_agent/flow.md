# Flow: Exactly Once Agent

```mermaid
flowchart TD
    U[Task: incident follow up] --> L[Agent loop<br/>agent.run_task]
    L -->|chat with TOOLS| M[(Ollama model<br/>or FakeClient)]
    M -->|tool call| R[Run.call<br/>validate args]
    R -->|list_tickets / get_ticket| D[(OpsDesk service)]
    R -->|finish| E[End: finished]
    R -->|write| K{guard on?}
    K -->|yes| H[key = sha256 run, tool, canonical args]
    H --> J{journal has key?}
    J -->|done| DD[answer from journal<br/>not repeated]
    J -->|unknown| DU[refuse: may already be applied]
    J -->|new or failed| I[journal: intent]
    K -->|no: naive baseline| I
    I --> A[journal: attempt]
    A -->|write with key| D
    D -->|ok, maybe replayed| OK[journal: done]
    D -->|timeout| T{retries left?}
    T -->|yes, same key| A
    T -->|no| UN[journal: unknown]
    D -->|503 or bad input| F[journal: failed]
    OK --> L
    DD --> L
    DU --> L
    UN --> L
    F --> L
    E --> V[check_effects on the service's effect list<br/>missing, duplicate, unexpected]
    V --> P[PASS when finished and every expected effect happened once]
```

## How it works

1. The model gets the task and seven tools: two reads, four writes and `finish`.
2. `Run.call` validates the arguments (strings, required fields, status enum) and strips whitespace.
3. Reads go straight to the `OpsDesk`. Writes go through the `Executor`.
4. With the guard on, the executor hashes the run id, tool and canonical arguments into a key. If the journal already has that key as `done`, the stored result is returned and nothing is sent; if it is `unknown`, the write is refused.
5. Otherwise the journal records the intent, then each attempt. The service applies the write once per key, so a retry after a lost reply gets the stored result (`replayed`).
6. Timeouts are retried with the same key (2 retries). If all attempts time out the action is `unknown`; a 503 or bad input is `failed` and may be asked again.
7. The verdict ignores the model's words and the journal. It counts the service's applied effects against the scenario's expected effects (`$new` is the created ticket id).
8. With `--no-guard` there is no key and no journal lookup, so a retry after commit or a repeated call applies twice. The controls show both.

## Fault kinds

| Fault | Applied? | Caller sees | Guarded result |
| --- | --- | --- | --- |
| `timeout_before` | no | timeout | retry applies it once |
| `timeout_after` | yes | timeout | retry is replayed by key, once |
| `error` | no | 503 | `failed`, model may ask again |
| `timeout_after` on every attempt | yes, once | timeouts | `unknown`, never resent |
