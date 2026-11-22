# Flow: Exactly Once Agent

```mermaid
flowchart TD
    U[Task: incident follow up] --> RS{resume?}
    RS -->|no| L[Agent loop<br/>agent.run_task]
    RS -->|yes| LD[load journal file<br/>same run id, same desk]
    LD --> RC[reconcile: each intent or unknown<br/>desk.lookup by key]
    RC -->|found| RD[settle done, recovered]
    RC -->|not found| RF[settle failed, may be sent once<br/>restore approval if used]
    RD --> RN[tell the model what is done<br/>and what was not applied]
    RF --> RN
    RN --> L
    L -->|chat with TOOLS| M[(Ollama model<br/>or FakeClient)]
    M -->|tool call| R[Run.call<br/>validate args]
    R -->|list_tickets / get_ticket| D[(OpsDesk service)]
    R -->|finish| E[End: finished]
    R -->|write| K{guard on?}
    K -->|yes| H[key = sha256 run, tool, canonical args]
    H --> J{journal has key?}
    J -->|done| DD[answer from journal<br/>not repeated]
    J -->|unknown| DU[refuse: may already be applied]
    J -->|new or failed| G{sensitive and<br/>approver set?}
    K -->|no: naive baseline| G
    G -->|no| I[journal: intent]
    G -->|yes| AP{approver: token = key<br/>consume once, same args}
    AP -->|approved| I
    AP -->|denied or refused| DN[not sent, not journalled]
    DN --> L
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
    I -->|page_oncall: no keys| PG[marker = pages the team has<br/>journalled with the intent]
    PG --> PA[journal: attempt, send without key]
    PA -->|ok| OK
    PA -->|timeout| PB{pager can be read?}
    PB -->|no| ES[journal: unknown<br/>ESCALATE to a human, never retried]
    PB -->|yes| PR{same page after marker?}
    PR -->|found| OK
    PR -->|not found, retries left| PA
    PR -->|not found, none left| F
    ES --> L
    I -.->|crash_at N: die before<br/>journal event N| X[end: crashed, exit 3<br/>desk and journal file survive]
    X -.-> RS
    E --> B[bind_tickets: each expected create binds<br/>$new or $second by team and title]
    B --> V[check_effects on the service's effect list<br/>missing, duplicate, unexpected, out of order]
    V --> P[PASS when finished and every expected effect<br/>happened once, in the declared order]
    V --> GR[rubric N/4: completion, exactly once,<br/>unknowns named as uncertain in the summary,<br/>steps within +2 of the reference]
    EV[eval: scenario x seed 0..N-1] --> FS[fault_schedule scenario, seed<br/>seed 0 clean, else each attempt faulted<br/>with probability rate]
    FS --> GON[run_task guard on, fresh desk]
    FS --> GOFF[run_task guard off, fresh desk]
    GON --> V
    GOFF --> V
    P --> SUM[Summary rows per scenario and guard + ALL:<br/>pass rate, dup and missing runs and effects,<br/>unknown, escalated, mean rubric]
    SUM --> INV{guard on produced<br/>a duplicate?}
    INV -->|no, pass rate >= floor| X0[exit 0]
    INV -->|yes, or below floor| X1[exit 1]
    P --> REC[eval --record: one JSON report per run<br/>with model, seed, rate, kinds]
    REC --> RP[report FILE...: Row.add_record per line,<br/>last record per run key wins, one Summary per model]
    RP --> SUM
    RP --> RES[results/run_baseline.sh rebuilds<br/>results/RESULTS.md]
```

## How it works

1. The model gets the task and nine tools: three reads (`list_tickets`, `get_ticket`, `list_pages`), five writes and `finish`.
2. `Run.call` validates the arguments (strings, required fields, status enum) and strips whitespace.
3. Reads go straight to the `OpsDesk`. Writes go through the `Executor`.
4. With the guard on, the executor hashes the run id, tool and canonical arguments into a key. If the journal already has that key as `done`, the stored result is returned and nothing is sent; if it is `unknown`, the write is refused.
5. If an approver is set and the tool is sensitive (`send_notice`, `set_status`), the gate asks the approver about this exact write. The token is the action key; it is used once and only with the same tool and canonical arguments. A denied or refused write is never sent and leaves no journal entry, and a denied write is not asked again. A replay of an approved write never reaches the gate, because step 4 answers it from the journal.
6. Otherwise the journal records the intent, then each attempt. The service applies the write once per key, so a retry after a lost reply gets the stored result (`replayed`).
7. Timeouts are retried with the same key (2 retries). If all attempts time out the action is `unknown`; a 503 or bad input is `failed` and may be asked again.
8. The verdict ignores the model's words and the journal. It counts the service's applied effects against the scenario's expected effects (`$new` is the created ticket id).
9. With `--no-guard` there is no key and no journal lookup, so a retry after commit or a repeated call applies twice, and the gate approves per tool, so a replayed approved write passes unasked. The controls show all three.

10. Crash and resume (day 3): `crash_at=N` kills the run just before it writes journal event N, so the desk may hold a write the journal never settled. `resume` reloads the journal file with the same run id, reads every `intent` or `unknown` action back from the desk by key, settles it `done` (found) or `failed` (not found, may be sent once), restores a used approval for a write that never landed, and tells the model what is already done. Without the guard there is no key to read back, so the restart repeats everything.

11. Writes without keys (day 4): `page_oncall` goes to a pager that ignores idempotency keys, so a resend is always a second page. Before the first attempt the executor reads how many pages the team already has (the marker) and journals it with the intent. After a timeout it probes `list_pages` for the same message after the marker: found means the page landed (settle `done`, never resend), not found means one more attempt is safe. If the pager cannot be read (`--no-probe`), a timeout is settled `unknown` at once, never retried, and listed as `ESCALATE` in the report so a human checks. A resume after a crash probes from the journalled marker in the same way, or escalates when it cannot.

12. Scenarios and the rubric (day 5): `rollback_announce` chains two statuses and two notices on one ticket and declares order pairs (in_progress before resolved before the all clear); the check compares the sequence numbers of the first matching effects. `team_handoff` creates two tickets; each expected create binds its own placeholder (`$new` for search, `$second` for payments) to the first matching create effect not yet bound, so the comment and notice must name both real ids. Every report then gets a rubric: completion and exactly once (together the verdict), whether each `unknown` write is named as uncertain in the finish summary, and calls over the scenario's `reference_steps`. The rubric never changes pass or fail.

13. Eval (day 6): `eval` runs each scenario on seeds 0 to N-1. `fault_schedule` turns `scenario|seed` into a fault plan: seed 0 is clean, and otherwise every attempt number a write tool can reach in the reference (its calls times 1 + max retries) is faulted with probability `rate`, kind drawn from `kinds`. Each plan runs twice on a fresh desk, guard on and off, and the reports fold into rows per scenario and guard plus ALL rows. The exit code holds the invariant of the week: any duplicated effect with the guard on is exit 1.

14. Report and results (day 7): `eval --record` writes one run report per line with model, seed, rate, kinds and the probe flag. `report FILE...` folds those lines through the same `Row.add_record` the live eval uses (last record per model, scenario, seed and guard wins) and prints one summary per model; exit 1 if any guarded run duplicated an effect, 2 for unreadable files. `results/run_baseline.sh` records qwen3:4b and rebuilds `results/RESULTS.md` from every `results/*_eval.jsonl`.

## Scenarios

| Scenario | Writes | What it stresses |
| --- | --- | --- |
| `outage_followup` | create, comment, notice, status | one new id chains four writes |
| `sev1_page` | create, page, notice | a pager without keys (probe or escalate) |
| `rollback_announce` | create, status x2, notice x2, comment | same tool twice with other arguments, order pairs |
| `team_handoff` | create x2, comment, status, notice | two new ids that must both reach the comment and notice |

## Pager outcomes (sev1_page, guard on)

| Fault on the page | Probe available | Result |
| --- | --- | --- |
| reply lost after it landed | yes | probe finds it: `done`, one page, no retry |
| lost before it landed | yes | probe finds nothing: one retry, one page |
| lost every time | yes | three probes find nothing: `failed`, no page |
| reply lost after it landed | no | `unknown`, escalated, one page, not retried |
| lost before it landed | no | `unknown`, escalated, no page (missing, never guessed) |
| crash after it landed, before `done` | yes | resume probes from the marker: `done` |
| reply lost after it landed, guard off | (not used) | blind retry: two pages |

## Crash points (reference run, 12 journal events)

| Crash before event | Desk at the crash | Journal at the crash | Resume |
| --- | --- | --- | --- |
| 1 (create intent) | nothing | empty | runs from the start |
| 3 (create done) | T-101 created | create intent, 1 attempt | read back: done, T-101 |
| 7 (notice intent) | ticket and comment | create, comment done | notice asked and sent once (approval asked again) |
| 8 (notice attempt) | ticket and comment | notice intent, approved | not applied: approval restored, sent once |
| 9 (notice done) | notice posted | notice intent, 1 attempt | read back: done, not resent |
| 13 or more | never fires | complete | no resume needed |

## Fault kinds

| Fault | Applied? | Caller sees | Guarded result |
| --- | --- | --- | --- |
| `timeout_before` | no | timeout | retry applies it once |
| `timeout_after` | yes | timeout | retry is replayed by key, once |
| `error` | no | 503 | `failed`, model may ask again |
| `timeout_after` on every attempt | yes, once | timeouts | `unknown`, never resent |

## Approval outcomes

| Case | Approver asked | Sent | Journal |
| --- | --- | --- | --- |
| first call to a sensitive write | yes | yes, once | intent, attempt, done |
| retry after a timeout | no (one approval per write) | same key | more attempts |
| replay of a done approved write | no | no | answered from the journal |
| denied | once | no | nothing |
| asked again after a denial | no | no | nothing |
| token with changed arguments | no | no | nothing, `refused` |
| naive gate, same tool again | no | yes, again | (no journal lookup) |
