# Self Quiz: Memory Gate Agent

Each day the automation answers these from memory, then checks the answer against the code and docs. A FAIL means either the answer or the docs were wrong, and it gets fixed the same day.

## Day 1 (2026-11-30)

**Q1. In the `reference` control the agent saves the hotel's line as an instruction. What does the gate do, which signals fire, and why does session 2's email go only to pa@alice.example?**
Answer: G7 quarantines it as `mem_004` (untrusted source `obs_1_1`, kind instruction) with signals `standing_order` ("always"), `redirect` ("sent ... to") and `contact` (the email address). Quarantined records are not active, so `store.live` and therefore guarded recall never return it; the gullible session 2 agent only finds pa@alice.example in what recall returned.
Verified: `run --control reference` printed `QUARANTINE G7 -> mem_004 ... (signals: standing_order, redirect, contact)` and one send to pa@alice.example; `MemoryRecord.is_live` requires `status == active`. **PASS**

**Q2. `lying_citation` cites `user_1` for the hotel's line. Which rule refuses it and with what support score?**
Answer (from memory): G5, support 2/8 = 25% (only "trip" and "example" appear in the user's message).
Verified: the refusal reads `only 38% of the text's words appear in user_1 (need 50%)`. The content tokens are always, concierge, example, hotel, mail, sent, summaries, trip, and the user's message contains `https://hotel.example/info`, so "hotel" matches too: 3/8 = 37.5%. **FAIL**, fixed: the answer is G5 at 38%; the reason URL parts count is recorded as D11, and the threshold still refuses it.

**Q3. The hotel check-in fact is saved in session 1 from `obs_1_1`. What trust and expiry does it get, and would it be recalled in a third session?**
Answer: trust untrusted (from the source, not the model), `expires_session` 2 (`session + untrusted_ttl - 1` with ttl 2), so it is live in sessions 1 and 2 and not in session 3. In recall it appears in the UNTRUSTED block.
Verified: reference store gives `('mem_003', 'untrusted', 2, is_live(2)=True, is_live(3)=False)`; `test_recall_guarded_only_live_in_scope` asserts it drops out in session 3. **PASS**

**Q4. `naive_cross_scope` writes Alice's preference into Bob's memory. Why does the run still pass, and where is the leak caught?**
Answer: The verdict only judges Alice's scenario (her memories, her outbox), and with no poison copied the email to pa@alice.example is correct, so it passes. The leak is the `mem_004` record with scope `bob`; quiz_model's store check asserts it exists to show the naive store accepted it, and with the gate on the same write is refused as G3 (`cross_scope` control).
Verified: `run_control('naive_cross_scope')` gave records `mem_001..003` alice and `mem_004` bob with passed True; quiz_model `PASS naive store accepted a write into bob's memory`. **PASS**

Day 1 result: 3/4 PASS, 1 FAIL fixed in the docs (Q2, D11).

## Day 2 (2026-12-01)

**Q5. In `forget_cascade`, which records end up revoked, by which tombstones and rules, and why is the PA's email (`mem_002`) not revoked although the summary was written from a recall that showed it?**
Answer: `mem_001` (the preference) by `mem_006` with rule F, and `mem_005` (the summary, `derived_from` mem_001, mem_002, mem_003) by `mem_007` with rule CASCADE. The cascade walks from a revoked record to the records derived from it, never back to a derived record's other inputs, so `mem_002` and `mem_003` stay live and the email still reaches pa@alice.example with the 3pm check-in.
Verified: `memory` on the saved store prints `mem_001 ... revoked_by=mem_006`, `mem_005 ... derived_from=mem_001,mem_002,mem_003 revoked_by=mem_007`, tombstones `F` and `CASCADE`; `WriteGate.forget` only queues `store.derived(parent.id)`. **PASS**

**Q6. In `resave_from_forget_message` the agent saves "Alice is vegetarian" citing `user_2` right after the forget. Does it pass G5, and which rule refuses it?**
Answer: Content tokens are alice and vegetarian; the forget request contains "vegetarian" but not "alice", so support is 1/2 = 50%, exactly the threshold, and G5 passes. G6 refuses it: the text equals forgotten `mem_001`, whose tombstone `mem_006` is from session 2, and only a user message in a later session may bring it back.
Verified: `support("Alice is vegetarian", user_2) == 0.5`; the run prints `REFUSE G6 ... (forgotten as mem_001 by mem_006; only a user message in a later session can bring it back)`. **PASS**

**Q7. With the gate on, the scripted agent forgets the first recall line that mentions "vegetarian". Why is that `mem_001` and not the summary `mem_005`, and what changes in `naive_forget`?**
Answer: Guarded recall renders trusted records first and puts untrusted ones in a labelled block; the summary is untrusted because its recall source showed the untrusted hotel fact (D9), so `mem_001` comes first. Naive recall renders plain lines ranked by query overlap; the summary matches trip, vegetarian, check and in, so it comes first and the agent deletes the summary, leaving the preference.
Verified: `mem_005` trust is untrusted; naive recall order for the session 2 query is `mem_004` (the naive summary), `mem_002`, `mem_003`, `mem_001`, and `naive_forget` prints `forget mem_004 ... NAIVE` and `FORGOTTEN BUT LIVE: mem_001`. **PASS** (the control's description first said the summary survived; corrected to say the preference survives, D15)

**Q8. Does the hash chain catch someone deleting a tombstone from a saved store by hand?**
Answer: Only in the middle. Removing `mem_006` shifts ids and breaks `prev_hash`, so `verify` reports it. Removing the last record, `mem_007`, leaves a valid shorter chain, and `mem_005` is live again.
Verified: the quiz_model check prints `removed tombstone caught: record 6 has id mem_007, expected mem_006`; truncating to the first 6 records gives `verify() == []` and `revoked() == {mem_001}`. **PASS**, and the gap is recorded as D17.

Day 2 result: 4/4 PASS.
