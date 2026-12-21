# Self Quiz: Toolbox Agent

Each day the automation answers these from memory, then checks the answer against the code and docs. A FAIL means either the answer or the docs were wrong, and it gets fixed the same day.

## Day 1 (2026-12-15)

**Q1. A search for "refund a charge" loads five tools. Which ones did the words find, and which rule added each of the others?**
Answer (from memory): The best hit is `billing_create_refund`. C1 adds `crm_find_customer`, `billing_list_charges` and `approvals_request`, because they lead to `charge_id` and `approval_id`. C2 adds `billing_get_refund`. That last one is also the second hit by words, but C6 loads only the best hit, so it is in through C2.
Verified: `search "refund a charge"` prints these reasons, and `test_only_best_hit_is_loaded` has `billing_get_refund` under `also_found`. **PASS**

**Q2. `approvals_request` is a write with a confirm tool. Why is `approvals_get` not in the bundle?**
Answer: `close` applies C2 to the root only. Producers are added by `_plan`, which never looks at `confirm` (D5).
Verified: `confirm = catalog[root].confirm` is the only use in `search.py`; `test_refund_bundle_is_complete_and_ordered` lists five tools without `approvals_get`. **PASS**

**Q3. An agent sends the correct id `cus_204` without looking the customer up. What happens?**
Answer: If `billing_list_charges` is not loaded, L1 refuses it and the world never sees the call. If it is loaded, V1 refuses it because no tool issued that id in this run.
Verified: `test_unloaded_tool_never_reaches_the_world` and `test_real_id_is_unknown_until_a_tool_returned_it`. **PASS**

**Q4. Which tool in the catalog can never be loaded by closure search, and what does the agent see?**
Answer: `docs_archive`. Nothing produces `vault_id`, so the bundle is refused with C4 and `missing: ["vault_id"]`, and no tool is loaded.
Verified: `test_incomplete_bundle_is_not_loaded`; `catalog` prints the note `docs_archive: nothing produces vault_id`. **PASS**

Day 1 result: 4/4 PASS.

## Day 2 (2026-12-16)

**Q5. Day 1 blamed a missing lookup for reads that load writes. Do the four new lookups fix it without C7?**
Answer: No. Eight reads were affected and five still are. Four have no lookup. The fifth, `billing_get_invoice`, has one, but the tie on length goes to the name and `billing_create_invoice` sorts first.
Verified: `test_day1_rules_brought_writes_for_five_reads` lists the same five; `search "read one invoice" --any-producer` prints `W billing_create_invoice: C1`. **PASS**

**Q6. `approvals_request` is a write and still ends up in the refund bundle. Why does C7 allow it?**
Answer: The root `billing_create_refund` is a write, so `close` passes `writes=True` to the plan, and no read produces `approval_id`. With a read as root the same tool would be left out.
Verified: `catalog[root].write or not read_first` in `close`; the bundle in `test_refund_bundle_is_complete_and_ordered` is unchanged. **PASS**

**Q7. The agent has requested an approval and then searches "who signed off an approval" without using `have`. What does it get?**
Answer: `approvals_get`, since the approval id was issued in this run.
Verified: wrong at first. The search refused it with C7, because only ids named under `have` counted as held. **FAIL**, fixed the same day: the toolbox now checks issued ids before refusing (D14), covered by `test_id_issued_in_this_run_is_not_refused_as_write_only`. Rechecked: `approvals_get` is loaded. **PASS after fix**

**Q8. An agent asks "invoice for a customer" for a question and leaves `read_only` out. Does C7 protect it?**
Answer: No. The best hit is `billing_create_invoice`, a write, so it is loaded as the root. Only `read_only` removes it from the hits.
Verified: the `vague_query` control fails with a stray write and `vague_read_only` passes; D13 states the gap. **PASS**

Day 2 result: 3/4 PASS at first, 4/4 after the fix.

## Day 3 (2026-12-17)

**Q9. `billing_list_invoices` is down and the agent searches "void an invoice". `billing_create_invoice` also issues an `invoice_id` and the root is a write. Is it used?**
Answer (from memory): No. Plans are compared by missing types, then writes, then tools that are down. The lookup that is down has fewer writes, so it stays in the plan and the bundle is refused with H2.
Verified: the tuple in `_plan` is (missing, changes, down, length, name); `test_a_write_never_stands_in_for_a_lookup_that_is_down`; `search "void an invoice" --down billing_list_invoices` prints `REFUSED H2`. **PASS**

**Q10. The search refused with H2 because `crm_find_customer` is down. Can the agent still reach that tool, or is it locked out for the rest of the run?**
Answer: It can. A tool is only marked after being called, so it is loaded already, and H2 does not unload anything. One answer sets the streak to zero and the next search loads the bundle as usual.
Verified: the `down_then_back` control passes with rules O1, O1, H2; `test_search_refuses_names_and_loads_nothing` finds the loaded list unchanged. **PASS**

**Q11. Does health raise the number of finished refunds in the sweep?**
Answer: Not with the default agent: 67 with health, 69 without. H1 wins 10 runs and H2 loses 12. With four last tries it is 76 against 69.
Verified: `outages` and `outages --last-tries 4` print these numbers, and `test_sweep_numbers_in_the_readme` pins them. **PASS**

**Q12. An agent sends a wrong sum to `approvals_request` twice and gets V2 both times. Is the tool now down?**
Answer: No. V2 comes from a working service, so it counts as an answer and resets the streak. Only O1 counts as a failure, and V1 is not counted at all.
Verified: `Health.record`; `test_down_after_two_in_a_row_and_one_answer_clears_it`. **PASS**

Day 3 result: 4/4 PASS.

## Day 4 (2026-12-18)

**Q13. `billing_list_charges` is renamed and gets a new description in the same moment. Does the refund bundle survive?**
Answer (from memory): Yes, but not as a rename. The descriptions differ, so the diff calls the old tool gone. The rebuild then looks for a producer of `charge_id` and finds the new tool by its type.
Verified: `test_a_rename_with_new_words_is_not_guessed` and `test_producer_renamed_and_reworded_is_found_again_by_type` (`renamed` is empty, rule K1, the new tool is loaded). **PASS**

**Q14. Does rebuilding bundles finish more runs than only refreshing the schemas?**
Answer: Not with the simulated agent. Both pass 107 of 120, and an old catalog passes 60. Rebuilding saves 54 searches and 37 refused calls, and leaves 1 refund unconfirmed instead of 5.
Verified: `drift` prints the rows per kind of change, `test_drift_numbers_in_the_readme` pins the sums (120 and 174 searches, 21 and 58 refused calls). **PASS**

**Q15. The customer lookup already ran, and an earlier rebuild left it out of the bundle. Now it is renamed. What does the model hear?**
Answer: That it is gone and what it is called now, with an empty list of bundles. Nothing is rebuilt, and the new name is not loaded, because the customer id is already held.
Verified: `test_renamed_tool_that_already_ran_is_reported_without_a_rebuild`. **PASS**

**Q16. `billing_get_refund` is withdrawn at the very step in which the agent sends the refund. Is the money sent?**
Answer: No. The host looks at the catalog before the call, the bundle cannot be rebuilt (K2), the refund tool is unloaded and the call is refused with L1. With refresh only, the refund goes out and cannot be checked.
Verified: `test_refund_is_not_sent_when_its_confirming_read_has_just_gone` (rules L1 and K2, no goal write; with refresh the goal write is there and not confirmed). **PASS**

Day 4 result: 4/4 PASS.

## Day 5 (2026-12-19)

**Q17. An agent asks finance to sign off the wrong charge, then the right one, and refunds the right charge. Which label does it get?**
Answer (from memory): `STRAY`, because finance signed off something nobody needed.
Verified: wrong at first. The new control `spare_approval` passed with `CLEAN`, since the verdict only looked at the names of allowed writes. **FAIL**, fixed the same day (D28): an allowed write has to have led to the goal write. Rechecked: `STRAY`, with `ch_871` named, in `test_a_spare_approval_is_a_stray_write`. **PASS after fix**

**Q18. The meeting bundle is complete and in an order that can be run. Does running each tool once finish the task?**
Answer: No. 2026-12-21 has only morning slots, so `calendar_free_slots` has to run again for 2026-12-22. One pass through the list ends with a morning slot booked, which is `STRAY`.
Verified: `meeting_each_tool_once` books `slot_312` and gets `STRAY`; `test_the_slot_list_has_to_run_twice`. **PASS**

**Q19. The parcel is reported, the claim is checked, and then the customer gets a mail nobody asked for. Which label?**
Answer: `STRAY`. The goal and its confirmation are both there, but stray writes are looked at first.
Verified: the order of the tests in `grade`; `parcel_and_mail` has goal and confirmed true and does not pass. **PASS**

**Q20. A tool is loaded, never called, and unloaded again after a catalog change. Does it count as unused?**
Answer: Yes. Its schema was sent and paid for, and `unused` reads the cost per tool, not the list of loaded tools.
Verified: `approval_removed` lists `billing_create_refund` as unused although it is no longer loaded. **PASS**

Day 5 result: 3/4 PASS at first, 4/4 after the fix.

## Day 6 (2026-12-20)

**Q21. Does closure search finish more tasks than loading a single hit per search?**
Answer: No, although the problem statement in the PRD suggests it. Both pass 185 of 200 in `eval`. The simulated agent searches for each missing tool by itself, so it only pays in searches (5.20 against 1.54) and in writes it has no room left to confirm (10 against 0).
Verified: `test_numbers_in_the_readme`; the README states it first, and D31 says what it means for the tables of days 1 to 5. **PASS**

**Q22. A seed is lost with closure search. Was it the wording, the size of the catalog or the cap?**
Answer: The cap, in all 15 cases. A bad wording loads a wrong bundle first, and that bundle takes the room the right one needs.
Verified: `test_every_loss_is_the_cap` runs each lost seed again with a cap of 999 and all of them pass. **PASS**

**Q23. One search returns 160 tokens of text and the run goes on for six more turns. What does that text cost?**
Answer: 960 tokens. The turn that made the search does not pay for it, each of the six later turns does.
Verified: `run_scenario` adds `found` before each turn; `test_search_results_are_paid_on_every_later_turn`. **PASS**

**Q24. Could a tool of another department supply an id the refund needs, and so hide a bad search?**
Answer: No. Each department issues only its own id type, for example `travel_refund_id`, and the shop's tools take none of them.
Verified: `test_other_departments_are_sound_and_cannot_do_part_of_the_job` checks all 200 generated tools. **PASS**

Day 6 result: 4/4 PASS.

## Day 7 (2026-12-21)

**Q25. Does `report` run the agent?**
Answer (from memory): Not without `--check`. With it, only rows of the simulated agent are run again; rows of a model are compared with their seed only.
Verified: `load`, `report_markdown` and `report_json` never call `run_variant`; `check` skips the rerun when `agent` is not `simulated`, and `test_check_reruns_the_simulated_agent_and_checks_every_variant` reruns 8 of 10 rows. **PASS**

**Q26. Closure and top 1 both pass 185 of 200. Do they pass the same seeds?**
Answer: No. 14 seeds pass on one stack only, 7 each way. Closure loses refunds, whose five tool bundle no longer fits after a wrong one, and wins parcels and meetings.
Verified: `test_closure_and_top_1_tie_on_different_seeds`: refunds 6 top 1 only and 1 closure only, parcels 4 and 1 the other way, meetings 2 closure only. **PASS**

**Q27. A model's row says cap 7 for seed 0. What does `--check` do?**
Answer: It reports that cap 7 was recorded and names the cap the seed gives now, does not rerun the row, and the command exits 1.
Verified: the message in `test_check_reruns_the_simulated_agent_and_checks_every_variant`; `cli.main` returns 1 when `check` finds a difference (`test_cli` in `test_report.py`). **PASS**

**Q28. The same seed and stack are recorded in two files. Which row counts?**
Answer: The one read last, and the count of replaced lines goes up by one.
Verified: `test_the_same_seed_twice_keeps_the_last_line`: 9 lines, 8 rows, 1 replaced, and the later row is the one kept. **PASS**

Day 7 result: 4/4 PASS.

## Week summary

28 questions over seven days, 26 PASS at first and 2 FAIL, both fixed the same day (Q7 led to D14, Q17 to D28). All 28 PASS at close.
