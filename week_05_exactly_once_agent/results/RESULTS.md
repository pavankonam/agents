# Week 05 results

Rebuilt by `bash results/run_baseline.sh` from every `results/*_eval.jsonl` (D39).
Seed 0 has no faults; every other seed draws a fault plan from `scenario|seed`.

Model `fake`, 10 seeds per scenario (seed 0 clean), fault rate 0.25, kinds timeout_before, timeout_after, error, pager probe on.

| scenario | guard | pass | pass rate | runs with a duplicate | runs with a missing write | duplicated effects | missing effects | unknown | escalated | rubric |
|---|---|---|---|---|---|---|---|---|---|---|
| outage_followup | on | 6/10 | 60% | 0 | 4 | 0 | 9 | 0 | 0 | 3.6/4 |
| outage_followup | off | 3/10 | 30% | 3 | 4 | 3 | 9 | 0 | 0 | 3.3/4 |
| rollback_announce | on | 5/10 | 50% | 0 | 5 | 0 | 10 | 1 | 0 | 3.4/4 |
| rollback_announce | off | 4/10 | 40% | 1 | 5 | 1 | 10 | 1 | 0 | 3.3/4 |
| sev1_page | on | 10/10 | 100% | 0 | 0 | 0 | 0 | 0 | 0 | 4.0/4 |
| sev1_page | off | 9/10 | 90% | 1 | 0 | 1 | 0 | 0 | 0 | 3.9/4 |
| team_handoff | on | 7/10 | 70% | 0 | 3 | 0 | 5 | 1 | 0 | 3.6/4 |
| team_handoff | off | 4/10 | 40% | 4 | 3 | 5 | 5 | 1 | 0 | 3.3/4 |
| ALL | on | 28/40 | 70% | 0 | 12 | 0 | 24 | 2 | 0 | 3.65/4 |
| ALL | off | 20/40 | 50% | 9 | 12 | 10 | 24 | 2 | 0 | 3.45/4 |
