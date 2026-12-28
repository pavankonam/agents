# Week 10 results

Rebuilt by `report` from rows written by `seeded --out` (D28). Each repository comes from a seed and a
shape; its answers come from the generator's plan. The agents are habits written as code (D20, D24),
so the numbers repeat exactly; a model picks its own tools and words.

## Headline: 27 distinct repositories, each question once

| Setup | Right | WRONG | ERRORS | WASTEFUL | CLEAN | Mean calls | Graph calls | Mean context tokens | Mean unused tokens |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| files | 52 of 81 | 29 | 0 | 1 | 51 | 5.9 | 0 | 3007 | 104 |
| graph | 65 of 81 | 16 | 0 | 0 | 65 | 2.37 | 81 | 1643 | 0 |
| graph_unused | 52 of 81 | 29 | 0 | 1 | 51 | 5.9 | 0 | 4890 | 104 |
| both | 65 of 81 | 16 | 0 | 0 | 65 | 3.37 | 81 | 2549 | 0 |
| both_selective | 65 of 81 | 16 | 0 | 1 | 64 | 5.22 | 20 | 4251 | 52 |

On the 52 questions that `graph` and `files` both answer right, `graph` uses 1860 mean context tokens against 3158, and is cheaper on 49 of them.

## By question kind (distinct repositories; passed/runs, mean context tokens)

| | files | graph | graph_unused | both | both_selective |
| --- | --- | --- | --- | --- | --- |
| direct | 17/27, 2509 | 27/27, 1249 | 17/27, 4187 | 27/27, 2100 | 27/27, 3328 |
| impact | 8/27, 3234 | 11/27, 1268 | 8/27, 5195 | 11/27, 2118 | 11/27, 4138 |
| method | 27/27, 3278 | 27/27, 2411 | 27/27, 5287 | 27/27, 3428 | 27/27, 5287 |

## By factor, one at a time around the base shape

Base: 8 modules, alias rate 0.3, depth 2, untyped share 0.3. Each cell is 3 seeds by 3 questions.

| factor = value | files | graph | graph_unused | both | both_selective |
| --- | --- | --- | --- | --- | --- |
| modules = 4 | 5/9, 2608 | 7/9, 1607 | 5/9, 4309 | 7/9, 2502 | 7/9, 3807 |
| modules = 8 | 6/9, 3100 | 7/9, 1588 | 6/9, 5014 | 7/9, 2487 | 7/9, 4373 |
| modules = 16 | 6/9, 3285 | 7/9, 1591 | 6/9, 5306 | 7/9, 2496 | 7/9, 4694 |
| alias_rate = 0.0 | 7/9, 3106 | 7/9, 1588 | 7/9, 5020 | 7/9, 2483 | 7/9, 5020 |
| alias_rate = 0.3 | 6/9, 3100 | 7/9, 1588 | 6/9, 5014 | 7/9, 2487 | 7/9, 4373 |
| alias_rate = 0.7 | 3/9, 3082 | 7/9, 1588 | 3/9, 4996 | 7/9, 2496 | 7/9, 3194 |
| depth = 1 | 7/9, 2800 | 9/9, 1588 | 7/9, 4607 | 9/9, 2482 | 9/9, 4096 |
| depth = 2 | 6/9, 3100 | 7/9, 1588 | 6/9, 5014 | 7/9, 2487 | 7/9, 4373 |
| depth = 3 | 6/9, 2907 | 7/9, 1591 | 6/9, 4750 | 7/9, 2487 | 7/9, 4351 |
| untyped_share = 0.0 | 6/9, 3106 | 7/9, 1268 | 6/9, 5020 | 7/9, 2110 | 7/9, 4380 |
| untyped_share = 0.3 | 6/9, 3100 | 7/9, 1588 | 6/9, 5014 | 7/9, 2487 | 7/9, 4373 |
| untyped_share = 0.7 | 6/9, 3070 | 7/9, 2376 | 6/9, 4984 | 7/9, 3395 | 7/9, 4345 |

## Impact questions at depth 2 or more, by wording

Wording 0 contains the cue "through other functions"; 1 and 2 do not (D24).

| wording | files | graph | graph_unused | both | both_selective |
| --- | --- | --- | --- | --- | --- |
| 0 | 6/8, 4638 | 8/8, 1311 | 6/8, 7150 | 8/8, 2156 | 8/8, 6170 |
| 1 | 0/7, 2333 | 0/7, 1249 | 0/7, 3928 | 0/7, 2092 | 0/7, 3274 |
| 2 | 0/9, 2837 | 0/9, 1250 | 0/9, 4645 | 0/9, 2113 | 0/9, 3167 |

Check: 540 rows rerun from their seeds, shapes and wordings, 0 differences.
