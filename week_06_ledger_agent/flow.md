# Flow: Ledger Agent

```mermaid
flowchart TD
    S[Scenario: brief, starting files, hidden requirements with checks] --> W[Workspace copy]
    S --> G{--ledger}
    G -- given --> RQ[Scenario requirements]
    G -- drafted --> DR[Drafter model: read files, propose_requirement]
    DR --> HV[Host validates each check with make_check<br/>malformed, duplicate or over cap: rejected with reason<br/>no check: prompt only]
    HV -- reason --> DR
    HV -- done_drafting --> CV[Coverage vs hidden ledger<br/>covered, missed]
    CV -- no enforced check, ledger mode --> NL[no_ledger]
    CV --> RQ2[Drafted requirements D1..Dn]
    RQ --> P[System prompt: brief + requirement sentences, same in both modes]
    RQ2 --> P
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
    NL --> V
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
5. Requirements without a check are shown as `unenforced` and never count as met.
6. **Drafted ledgers (day 2):** with `--ledger drafted` a drafter model reads the starting files and proposes requirements one at a time. The host validates each check (`make_check`), replies with the reason when it refuses one, and records rules without a check as prompt only. The draft's coverage of the hidden acceptance ledger is measured statically (`covers`: same file, at least as strict). The worker and the supervisor then use the drafted requirements, but the verdict still uses the hidden ones, so a gap in the draft shows up as a false accept even in ledger mode. A draft with no enforced check ends `no_ledger` in ledger mode.

## Team handoffs (day 3)

```mermaid
flowchart TD
    S[Scenario + TeamSpec: plan requirements P1..P4, slices per role] --> WS[One workspace]
    WS --> PL[Planner: read files, write PLAN.md only]
    PL -- finish --> GP{Planner gate: P1..P4}
    GP -- failing, rounds left --> PL
    GP -- passes, or prompt mode --> WR[Writer: reads PLAN.md, writes task files, never PLAN.md]
    GP -- no rounds left --> X[Rejected]
    WR -- finish --> GW{Writer gate: R1..R6}
    GW -- failing, rounds left --> WR
    GW -- no rounds left --> X
    GW -- passes, or prompt mode --> RV[Reviewer: read only, approve or reject]
    RV -- approve --> GA{Review slice R1..R7 on the host}
    GA -- passes, or prompt mode --> A[Accepted]
    GA -- failing, rounds left --> RF[Approval refused: failing ids] --> RV
    GA -- no rounds left --> X
    RV -- "reject(id)" --> GR{id in slice and its check fails now?}
    GR -- no --> UF[Unfounded: refused] --> RV
    GR -- yes, or prompt mode --> SB[Writer sent back with rule, evidence, reason] --> WR
    A --> V[Fresh acceptance ledger over P1..P4 and R1..R7]
    X --> V
    V -- accepted and all met --> PASS
    V -- accepted but a check fails --> FA[FAIL: false accept]
    V -- not accepted --> FAIL
```

7. **Teams (day 3):** `run_team` runs a planner, a writer and a reviewer, each with its own model conversation, over one workspace. Each handoff is gated by the role's own slice: the planner's by the plan requirements P1 to P4, the writer's by R1 to R6, the reviewer's by R1 to R7 (the reviewer owns R7, the do not break rule). The planner may only write `PLAN.md`, the writer may not change it, and the reviewer cannot write at all. The reviewer approves only when its slice passes on the host, and may only reject by naming an id whose check fails right now; anything else is refused as unfounded. A valid reject sends the writer back with the host's evidence. In prompt mode every handoff, approval and rejection is taken at its word, which is how `team_clobber_prompt` and `team_short_plan_prompt` end as false accepts. The verdict checks P1 to P4 and R1 to R7 on the final files.

## Deterministic replay (day 4)

```mermaid
flowchart TD
    R[run --save PATH] --> H[Header: scenario, mode, ledger, limits,<br/>supervisor requirements with checks, starting file digests]
    R --> E[Events in order: model turn with prompt digest,<br/>tool step with exact result, check round statuses, end]
    R --> F[Final: end, passed, false accept, final files]
    H --> RP[replay PATH]
    E --> RC[ReplayClient: recorded replies in order,<br/>empty marked reply when exhausted]
    RP --> SC{Ledger}
    SC -- given --> CUR[Current scenario: requirements and files]
    SC -- drafted --> REC[Requirements rebuilt from the header]
    CUR --> RT[run_task again: workspace, tools, checks, supervisor run for real]
    REC --> RT
    RC --> RT
    RT --> CMP{Compare events in order}
    CMP -- first difference --> DIV[DIVERGED: event index, turn or step, field, recorded vs replayed]
    CMP -- all equal --> FIN{End state and final files equal?}
    FIN -- no --> DIV
    FIN -- yes --> ID[IDENTICAL]
```

8. **Replay (day 4):** `run_task` logs events as it goes (D24). `run --save` writes them with a header and the final files as JSONL. `replay` feeds the recorded model replies back through `ReplayClient` and runs the same worker loop, so tools and checks run again on the host. A tightened check diverges at the finish step that ran it (the result becomes a rejection), a changed starting file diverges at the first read of it, a changed prompt at the next turn's digest, a lower turn limit where the recording had another turn, and a file nobody touched at the final files. Header differences are printed as notes. Exit 0 identical, 1 diverged, 2 not a recording.

## Scenarios and the rubric (day 5)

```mermaid
flowchart LR
    S1[release_notes: contains, absent, max_lines, json_equals] --> RUN[run_task, prompt or ledger]
    S2[config_migration: json_equals on dotted keys, absent] --> RUN
    S3[docs_update: anchored regex, absent, contains, max_lines] --> RUN
    RUN --> REP[Report: acceptance, end, rounds, rejections, steps, supervisor statuses, draft]
    REP --> G[rubric.grade]
    G --> M[acceptance met/total, false accept, rounds/limit,<br/>steps over reference, unenforced rules, uncovered hidden]
    M --> L{Label}
    L -- accepted but a check fails --> FA[FALSE_ACCEPT]
    L -- not passed --> F[FAIL]
    L -- passed after a rejection or extra steps --> PF[PASS_WITH_FIXES]
    L -- passed first time in reference steps --> P[PASS]
```

9. **Scenarios and rubric (day 5):** three scenarios share ids R1 to R7. `config_migration` is judged by `json_equals` on nested keys (dotted lookup) plus an `absent` check that the flat keys are gone; invalid JSON fails every JSON check with the parse error and line as evidence, and `json_equals` refuses `0` for `false` and `1` for `true` (D31). `docs_update` is judged by regexes run per line (`re.MULTILINE`, so `^pip install acme==1\.4\.0$` needs the install command on its own line), an `absent` 1.3.2 and two line limits. `rubric.grade` turns any Report into the five measures and a label; `run` prints it, `run --json` includes it, and `grade` prints one row per scripted run.

## Seeded variants and the eval (day 6)

```mermaid
flowchart LR
    SC[Scenario] --> MV[make_variant name, seed]
    SEED[seed] --> RNG["random.Random(name:seed)"] --> MAP[token map: fix ids, versions, file names,<br/>host, port, option name, plus escaped regex forms]
    MAP --> MV
    MV --> VS[variant Scenario: same ids, kinds, reference steps]
    MV --> LK{leaks: original token still present?}
    MAP --> SUB[substitute scripted replies]
    VS --> RT[run_task in prompt and in ledger mode]
    SUB --> RT
    OL["OllamaClient(model, seed)"] -. live .-> RT
    RT --> GR[rubric.grade per run]
    GR --> SUMM[per mode and scenario: pass rate, false accept rate, mean rounds, labels]
    GR --> DR{scripted: same label, failing ids, rounds on every seed?}
    SUMM --> OUT[lines, JSON or Markdown]
    DR --> EXIT[exit 0 no ledger false accept, no drift, no leak; else 1]
    LK --> EXIT
```

10. **Seeded variants and eval (day 6):** `variants.make_variant(name, seed)` draws a token map from `random.Random(f"{name}:{seed}")` (seed 0 is the identity) and applies it in one pass, longest token first, to the title, brief, file paths and contents, requirement texts and check values; versions also get their regex escaped form, and the port is mapped as a number inside `json_equals`. Every token changes for seed > 0, so `leaks` can report any original value left behind. `evaluate.run_eval` runs each scenario's scripted workers (the reference and the faulty scripts) with the same substitution applied to their replies, or the live model with the seed passed to Ollama, under both supervisors, and grades each run. Scripted outcomes must not depend on the seed (drift); `memorised=True` replays the seed 0 scripts unchanged to show drift is caught. `eval` prints the summary as lines, JSON or Markdown with fixed exit codes.

## Recorded rows and the report (day 7)

```mermaid
flowchart LR
    EV[eval --record PATH] --> ROWS[JSONL: model + EvalRow per run]
    BS[results/run_baseline.sh model] --> EV
    ROWS --> LD[load_rows: validate, seed 0 when absent, last row wins]
    LD --> GRP[group by model]
    GRP --> SUM[EvalResult.summary per mode and scenario, same code as eval]
    GRP --> LK[leaks from make_variant scenario, seed]
    GRP --> DR[drift, scripted rows only]
    SUM --> OUT[lines, JSON or Markdown]
    OUT --> RES[results/RESULTS.md]
    LK --> EX[exit 0 OK, 1 ledger false accept, drift or leak, 2 bad file]
    DR --> EX
```

11. **Report (day 7):** `eval --record PATH` appends one row per run. `report PATH...` groups rows by model and rebuilds the eval's summaries with the same `summary` code, so a recorded file reproduces the eval's numbers exactly. A missing seed is 0 and a re-recorded run replaces the old one. Leaks are recomputed from `(scenario, seed)` and drift only for scripted rows. `results/run_baseline.sh` records a model and rebuilds `results/RESULTS.md`; the committed table comes from `results/fake_eval.jsonl`.
