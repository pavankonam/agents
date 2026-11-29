# Week 06 results

Rebuilt by `bash results/run_baseline.sh` from every `results/*_eval.jsonl` (D39).
Seed 0 is each scenario as written; other seeds rename fix ids, versions, file names, host, port and option.
Scripted rows (model `fake`) are 12 workers per seed; a live model is one worker per scenario, mode and seed.

The qwen3:4b rows are not recorded yet: the automation's shell has no Ollama. Run `bash results/run_baseline.sh` on a machine with Ollama to add them.

## All models

| model | mode | runs | pass rate | false accept rate | mean rounds |
|---|---|---:|---:|---:|---:|
| fake | prompt | 36 | 25% | 75% | 0.00 |
| fake | ledger | 36 | 92% | 0% | 1.83 |

## Eval: fake, seeds 0 to 2

| scenario | mode | runs | pass rate | false accept rate | mean rounds | FALSE_ACCEPT | FAIL | PASS_WITH_FIXES | PASS |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| all | prompt | 36 | 25% | 75% | 0.00 | 27 | 0 | 0 | 9 |
| all | ledger | 36 | 92% | 0% | 1.83 | 0 | 3 | 24 | 9 |
| release_notes | prompt | 15 | 20% | 80% | 0.00 | 12 | 0 | 0 | 3 |
| release_notes | ledger | 15 | 80% | 0% | 2.00 | 0 | 3 | 9 | 3 |
| config_migration | prompt | 12 | 25% | 75% | 0.00 | 9 | 0 | 0 | 3 |
| config_migration | ledger | 12 | 100% | 0% | 1.75 | 0 | 0 | 9 | 3 |
| docs_update | prompt | 9 | 33% | 67% | 0.00 | 6 | 0 | 0 | 3 |
| docs_update | ledger | 9 | 100% | 0% | 1.67 | 0 | 0 | 6 | 3 |

Ledger mode false accepts: 0. Seed drift: 0. Leaked tokens: 0. Result: OK.

