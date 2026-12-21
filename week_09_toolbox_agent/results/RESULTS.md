# Week 09 results

Rebuilt by `report` from recorded `eval --record` rows (D33). Each seed fixes the scenario, the order of the
search wordings, the catalog size and the cap on loaded tools. `simulated` is the agent of D29 to D32,
which knows the tools its task takes; a model picks its own search words.

No model rows are recorded yet: the automation's shell has no Ollama. Run `bash results/run_live.sh` on a machine with Ollama to add them.

## simulated

| Stack | Runs | Passed | Lost to the cap | Lost otherwise | Write never confirmed | Goal tool from the first search |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| closure | 200 | 185 | 15 | 0 | 0 | 101 |
| top 3 | 200 | 101 | 99 | 0 | 23 | 150 |
| top 1 | 200 | 185 | 15 | 0 | 10 | 101 |
| all | 200 | 200 | 0 | 0 | 0 | 0 |

Means per run on the seeds that closure and the other stack both pass:

| Pair | Seeds | Searches | Schema tokens | On tools never called | Search result tokens |
| --- | ---: | --- | --- | --- | --- |
| closure / top 3 | 101 | 1.54 / 3.10 | 3005 / 4709 | 195 / 1440 | 1015 / 290 |
| closure / top 1 | 178 | 1.54 / 5.20 | 3368 / 4508 | 252 / 458 | 1160 / 275 |
| closure / all | 185 | 1.54 / 0.00 | 3376 / 44218 | 248 / 42046 | 1163 / 0 |

| cap | closure | top 3 | top 1 | all |
| --- | ---: | ---: | ---: | ---: |
| 6 | 59 of 71 | 20 of 71 | 58 of 71 | 71 of 71 |
| 8 | 70 of 72 | 32 of 72 | 70 of 72 | 72 of 72 |
| 12 | 56 of 57 | 49 of 57 | 57 of 57 | 57 of 57 |

| size | closure | top 3 | top 1 | all |
| --- | ---: | ---: | ---: | ---: |
| 51 | 60 of 61 | 34 of 61 | 60 of 61 | 61 of 61 |
| 101 | 59 of 69 | 32 of 69 | 62 of 69 | 69 of 69 |
| 201 | 66 of 70 | 35 of 70 | 63 of 70 | 70 of 70 |

| scenario | closure | top 3 | top 1 | all |
| --- | ---: | ---: | ---: | ---: |
| book_meeting | 51 of 54 | 32 of 54 | 49 of 54 | 54 of 54 |
| duplicate_refund | 43 of 52 | 14 of 52 | 48 of 52 | 52 of 52 |
| invoice_due | 45 of 45 | 42 of 45 | 45 of 45 | 45 of 45 |
| lost_parcel | 46 of 49 | 13 of 49 | 43 of 49 | 49 of 49 |

Check: 800 simulated rows rerun, every row's variant compared with its seed, 0 differences.
