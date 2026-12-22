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
