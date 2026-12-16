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
