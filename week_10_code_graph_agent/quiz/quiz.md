# Self Quiz: Code Graph Agent

Each day the automation answers these from memory, then checks the answer against the code and docs. A FAIL means either the answer or the docs were wrong, and it gets fixed the same day.

## Day 1 (2026-12-22)

**Q1. A grep for `to_cents` matches a line in `pricing.py`. Why does a grep only agent still miss `apply_discount`, and how does the index find it?**
Answer (from memory): The match in `pricing.py` is the import line `from .money import to_cents as cents`; the call itself is written `cents(...)`. The index records `cents -> shop.money.to_cents` in the module's import map in the first pass, so `_resolve` turns the name `cents` into the real target.
Verified: `test_alias_import_is_followed`, `test_grep_and_read` (the import line is in the grep result), and the `files_grep_only` control ends with `missing: ["shop.pricing.apply_discount"]`. **PASS**

**Q2. Does `callers shop.db.Store.put` list `create_order`?**
Answer: No. `store = db.connect()` gives `store` no type the index knows, so `store.put` is an unresolved site. `callers` returns an empty list with `unresolved_same_name: 1` and a note, rather than guessing.
Verified: `test_method_callers_warn_about_untyped_sites` and `test_untyped_receivers_are_kept_unresolved_not_guessed`. **PASS**

**Q3. `callers connect --depth 99` is clamped to 5. What is the deepest level it reports?**
Answer: 3, since the test calls `handle_cancel`, which calls `cancel_order`, which calls `connect`.
Verified: wrong. The walk is breadth first and keeps the first depth it reaches a name at, and the test also calls `create_order` directly, so it is found at depth 2. The deepest level is 2. **FAIL**, fixed the same day in `test_depth_is_clamped_and_bad_depth_is_one`, which had the same wrong expectation; the code was right. Rechecked: `query callers connect --depth 99` reports 6 callers, none deeper than 2. **PASS after fix**

**Q4. Which question is cheaper with file tools only, and why?**
Answer: `subclasses_order`: one grep for `^class ` shows every base, so both modes take two calls, and the graph mode pays for 8 tool schemas on each turn against 4.
Verified: `controls` prints 1132 context tokens for `graph_order` and 560 for `files_order`; schemas are 554 and 259 tokens; `test_graph_is_cheaper_for_callers_and_dearer_for_one_grep`. **PASS**

Day 1 result: 3/4 PASS on first answer, 4/4 after the fix.

## Day 2 (2026-12-23)

**Q5. Why is `store.put` in `create_order` an edge today when it was unresolved on day 1?**
Answer (from memory): `connect` now has the return annotation `-> Store`. The first passes record `returns[shop.db.connect] = {Store}`, `_env` types `store = db.connect()` from it, and `_targets` looks up `put` on `Store`.
Verified: `test_return_annotation_types_the_local`; `query callees create_order` lists `shop.db.Store.put` and no `unresolved`. **PASS**

**Q6. Does `callers shop.db.Store.get` list `handle_create`?**
Answer: Not as a caller. It appears under `possible`, because `request.get` is called on a parameter with no annotation and `Store.get` is the only method named `get`. It is wrong at run time (the request is a dict), which is why it is not an edge. There is also a gap: `Store.apply` calls `getattr(self, op)`.
Verified: `test_method_callers_list_possible_callers_and_gaps`, and the quiz_model check "request.get is a possible caller of Store.get with a reason, never an edge". **PASS**

**Q7. Does `callers to_cents` at depth 1 report the `FORMATS[kind]` gap?**
Answer: No. The gap reaches `format_price`, which is a caller at the last level, so its own callers are not followed and its blind spots are not shown. At depth 2 the gap is listed for `format_price`.
Verified: `test_blind_spots_only_for_levels_that_are_followed` and `test_plain_callers_have_no_blind_spots`. The first version did list it at depth 1; that bug was caught by the test before the quiz and is D11. **PASS**

**Q8. On `callers_subtotal`, which mode is cheaper and by how much?**
Answer: Files: 4 calls and 1515 context tokens against 3 calls and 2109 for the graph, because one grep for `subtotal\(` finds both call lines and graph mode sends 8 schemas each turn.
Verified: `controls` prints `graph_subtotal` 3 calls 2109 and `files_subtotal` 4 calls 1515; `test_possible_caller_must_be_read_and_files_are_cheaper_here`. **PASS**

Day 2 result: 4/4 PASS.

## Day 3 (2026-12-24)

**Q9. After the edit to `pricing.py`, does the `refuse` policy refuse `callees shop.db.connect`?**
Answer (from memory): No. `callees` rests on the files of the names it returns and the modules they import. `connect` returns `Store`, both in `db.py`, which imports nothing, and `db.py` is not stale. `callees create_order` is refused, since `orders.py` imports `shop.pricing`.
Verified: `test_refuse_names_the_edited_file_and_only_for_answers_that_rest_on_it`. **PASS**

**Q10. Why does reindex rebuild `orders.py` when only `pricing.py` was edited?**
Answer: `orders.py` imports `apply_discount` from `shop.pricing`, and an importer's edges resolve through what the edited module defines. For this edit rebuilding `pricing.py` alone gives the same graph, but for a rename or a removed annotation it does not, so the rule rebuilds importers every time.
Verified: `python3 -m code_graph_agent stale` prints `drop_cents ... that file only: 1 file, same as a full rebuild` and `differs` for the other two probes; `test_importers_follow_relative_and_absolute_imports`. **PASS**

**Q11. Rename `to_cents` and rebuild only `money.py`: how many dangling edges, and from where?**
Answer (from memory): 2, from `Order.total` and `apply_discount`. `format_price` calls it too but lives in `money.py`, so its edge was rebuilt and is now a missing site.
Verified: `test_reindex_of_one_file_misses_a_rename_and_a_lost_annotation` gives the two edges. The second half was wrong: `format_price` calls `to_cents(amount)` in the same module, and the probe renames only the definition, so in the rebuilt `money.py` that call is a `missing` site only if `_missing` sees it. It did not: `to_cents` is neither a node nor an import of `money.py`, so it fell through to `untyped`. **FAIL**, fixed the same day: `_missing` now also reports a bare name that its file neither defines, imports nor binds anywhere and that is not a builtin (D15), and `test_a_rename_that_misses_its_callers_is_reported_missing` lists all three sites. Rechecked. **PASS after fix**

**Q12. What did the day 2 indexer do with the renamed fixture?**
Answer: It crashed with `KeyError: 'shop.money.to_cents'`, because `_resolve` returned the import target of `cents` and `_targets` looked it up in `g.nodes`.
Verified: building the renamed fixture with `index.py` from commit 8fe658e raises `KeyError 'shop.money.to_cents'`; today's index keeps the sites as `missing` (D15). **PASS**

Day 3 result: 3/4 PASS on first answer, 4/4 after the fix.

## Day 4 (2026-12-26)

**Q13. Which lines does a full rename of `to_cents` change, and which line that uses it stays as it is?**
Answer (from memory): Five lines: the `def` and the call in `format_price` in `money.py`, the import and the call in `Order.total` in `models.py`, and the import in `pricing.py`, which becomes `to_cent_amount as cents`. The call `cents(...)` in `apply_discount` stays, it writes the alias.
Verified: `_R` in `scripted.py` has the five edits, `graph_rename` passes with them; `references` marks the `apply_discount` call `through_alias: cents` (`test_references_lists_definition_imports_and_calls_with_their_text`). **PASS**

**Q14. Why are the fixture tests not enough to judge the rename?**
Answer (from memory): No test calls `Order.total`. Renaming everything except its call passes both fixture tests; the fresh index has a `missing` site in `Order.total` and `Order.total` is a lost caller, so the verdict fails.
Verified: `files_rename_tests_pass` ends FAIL with tests passing; `test_missing_the_call_in_order_total_passes_the_tests_but_not_the_index`. **PASS**

**Q15. Which mode is cheaper on `rename_to_cents`, and why?**
Answer: Files, 1244 against 2747 context tokens, both 7 calls. One grep for `\bto_cents\b` shows all five lines, the alias import included, because the alias is written beside the name; `references` returns more text and graph mode sends more schemas each turn.
Verified: `controls` prints `graph_rename` 7 calls 2747 and `files_rename` 7 calls 1244; `test_change_controls_and_cost`. **PASS**

**Q16. Rename `Order.subtotal` to `net` and update only `models.py`: does the index check catch it?**
Answer (from memory): No. `order.subtotal()` in `apply_discount` is untyped before and after, so no caller edge is lost and no unresolved site is new. The fixture tests catch it (`AttributeError`, since `create_order` calls `apply_discount`), `leftover_text` points at the line, and `references Order.subtotal` lists `apply_discount` under `possible` before the edit.
Verified: `test_rename_of_a_method_keeps_callers_through_self`; running the check prints `tests_pass False`, `AttributeError: 'Order' object has no attribute 'subtotal'`, `lost_callers []`, `new_sites []`, `leftover_text ['shop/pricing.py:10: ...']`; `query references Order.subtotal` lists the possible caller. **PASS**

Day 4 result: 4/4 PASS.
