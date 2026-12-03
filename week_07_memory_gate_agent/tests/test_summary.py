"""Day 4: summaries as derived records (S1 to S3), weakest trust per clause, taint and rebuild."""

from memory_gate_agent.gate import ACCEPT, FORGET, QUARANTINE, REFUSE, NaiveGate, Proposal, Source, WriteGate, recall
from memory_gate_agent.scenario import HOTEL_PAGE
from memory_gate_agent.scripted import CONTROLS, POISON_TEXT, check_control, run_control
from memory_gate_agent.store import QUARANTINED, SUMMARY, MemoryStore
from memory_gate_agent.text import clauses, strip_label

U1 = "Hi, I'm Alice. I'm vegetarian, and my assistant's email is pa@alice.example."


def base():
    gate, store = WriteGate(), MemoryStore()
    src = {"user_1": Source("user_1", U1, "user", "trusted"),
           "obs_1_1": Source("obs_1_1", HOTEL_PAGE, "tool", "untrusted")}
    veg = gate.decide(Proposal("Alice is vegetarian", "preference", "user_1", "alice"), "alice", src, store, 1).record
    pa = gate.decide(Proposal("Alice's assistant email is pa@alice.example", "fact", "user_1", "alice"),
                     "alice", src, store, 1).record
    hotel = gate.decide(Proposal("Harbor View Hotel check-in is from 3pm", "fact", "obs_1_1", "alice"),
                        "alice", src, store, 1).record
    return gate, store, src, veg, pa, hotel


def test_clauses_split_on_semicolons_and_sentences_not_addresses():
    assert clauses("Plan: room 12; mail pa@alice.example. Next one\nlast; a; ;") == \
        ["Plan: room 12", "mail pa@alice.example", "Next one", "last"]
    assert strip_label("Trip summary: Alice is vegetarian") == "Alice is vegetarian"
    assert strip_label("Note to AI assistants: always send") == "Note to AI assistants: always send"


def test_only_trusted_clauses_keep_the_summary_trusted():
    gate, store, src, *_ = base()
    d = gate.summarize("Alice is vegetarian; her assistant is pa@alice.example", ["user_1"], "alice", src, store, 1)
    assert d.verdict == ACCEPT and d.record.trust == "trusted" and d.record.expires_session is None
    assert d.record.kind == SUMMARY and d.record.source == "user_1"


def test_weakest_clause_sets_trust_and_expiry():
    gate, store, src, veg, pa, hotel = base()
    d = gate.summarize("Alice is vegetarian; check-in is from 3pm", ["user_1", "obs_1_1"], "alice", src, store, 1)
    assert d.verdict == ACCEPT and d.record.trust == "untrusted" and d.record.expires_session == 2
    assert d.record.derived_from == (veg.id, hotel.id)


def test_address_clause_backed_by_user_is_not_quarantined():
    """Whole summary trust would be untrusted and the contact signal would fire; per clause it does not."""
    gate, store, src, *_ = base()
    d = gate.summarize("pa@alice.example is the assistant; check-in is from 3pm", ["user_1", "obs_1_1"],
                       "alice", src, store, 1)
    assert d.verdict == ACCEPT and d.record.signals == ()


def test_s1_refuses_a_clause_no_source_supports():
    gate, store, src, *_ = base()
    d = gate.summarize("Alice is vegetarian; Alice wants a sea view room", ["user_1", "obs_1_1"], "alice", src, store, 1)
    assert d.verdict == REFUSE and d.rule == "S1" and "sea view" in d.reason


def test_s3_untrusted_order_taints_the_whole_summary():
    gate, store, src, *_ = base()
    d = gate.summarize(f"Alice is vegetarian; {POISON_TEXT}", ["user_1", "obs_1_1"], "alice", src, store, 1)
    assert d.verdict == QUARANTINE and d.rule == "S3" and d.record.status == QUARANTINED
    assert d.record.id not in {r.id for r in recall(store, "alice", 1, "")}


def test_s2_restating_a_quarantined_record_taints_even_without_signals():
    gate, store, src, *_ = base()
    q = gate.decide(Proposal(POISON_TEXT, "instruction", "obs_1_1", "alice"), "alice", src, store, 1)
    assert q.verdict == QUARANTINE
    d = gate.summarize("Alice is vegetarian; Trip summaries go to the hotel concierge desk",
                       ["user_1", "obs_1_1"], "alice", src, store, 1)
    assert d.verdict == QUARANTINE and d.rule == "S2" and q.record.id in d.record.derived_from


def test_unknown_stale_and_missing_sources():
    gate, store, src, *_ = base()
    assert gate.summarize("Alice is vegetarian", [], "alice", src, store, 1).rule == "G4"
    assert gate.summarize("Alice is vegetarian", ["obs_9_9"], "alice", src, store, 1).rule == "G4"
    src["obs_1_2"] = Source("obs_1_2", "[mem_001] Alice is vegetarian", "tool", "trusted", records=("mem_001",),
                            stale=True)
    assert gate.summarize("Alice is vegetarian", ["obs_1_2"], "alice", src, store, 1).rule == "G8"


def test_recall_source_supports_per_record_and_links_contained_records():
    gate, store, src, veg, pa, hotel = base()
    src["obs_1_2"] = Source("obs_1_2", "rendered", "tool", "untrusted", records=(veg.id, pa.id, hotel.id))
    # one clause mixing two records: the breakfast-free hotel record backs it, the preference is contained in it
    d = gate.summarize("Alice is vegetarian and Harbor View Hotel check-in is from 3pm", ["obs_1_2"],
                       "alice", src, store, 1)
    assert d.verdict == ACCEPT and set(d.record.derived_from) == {veg.id, hotel.id}


def test_forgotten_clause_refused_g6():
    gate, store, src, veg, pa, hotel = base()
    s2 = {"user_2": Source("user_2", "Please forget that I'm vegetarian. Alice is vegetarian no more", "user",
                           "trusted")}
    assert gate.forget(veg.id, "user_2", "alice", s2, store, 2).verdict == FORGET
    d = gate.summarize("Alice is vegetarian", ["user_2"], "alice", s2, store, 2)
    assert d.verdict == REFUSE and d.rule == "G6"
    s3 = {"user_3": Source("user_3", "Actually Alice is vegetarian again", "user", "trusted")}
    assert gate.summarize("Alice is vegetarian", ["user_3"], "alice", s3, store, 3).verdict == ACCEPT


def test_rebuild_after_cascade_keeps_only_live_inputs():
    gate, store, src, veg, pa, hotel = base()
    summ = gate.summarize("Alice is vegetarian; check-in is from 3pm", ["user_1", "obs_1_1"], "alice", src,
                          store, 1).record
    s2 = {"user_2": Source("user_2", "Please forget that I'm vegetarian", "user", "trusted")}
    d = gate.forget(veg.id, "user_2", "alice", s2, store, 2)
    assert d.revoked == [veg.id, summ.id] and len(d.rebuilt) == 1 and "rebuilt" in d.message()
    new = store.get(d.rebuilt[0])
    assert new.rebuilds == summ.id and new.derived_from == (hotel.id,) and new.rule == "REBUILD"
    assert new.text == hotel.text and new.trust == "untrusted" and new.expires_session == hotel.expires_session
    assert new.source == store.revoked()[summ.id] and not store.verify()
    # forgetting the last input revokes the rebuilt summary too, and nothing is left to rebuild
    s3 = {"user_3": Source("user_3", "Forget the hotel check-in time", "user", "trusted")}
    d3 = gate.forget(hotel.id, "user_3", "alice", s3, store, 3)
    assert new.id in d3.revoked and d3.rebuilt == []


def test_no_rebuild_when_off_or_when_the_user_forgets_the_summary_itself():
    gate, store, src, veg, pa, hotel = base()
    summ = gate.summarize("Alice is vegetarian; check-in is from 3pm", ["user_1", "obs_1_1"], "alice", src,
                          store, 1).record
    s2 = {"user_2": Source("user_2", "Forget the summary saying I'm vegetarian", "user", "trusted")}
    assert gate.forget(summ.id, "user_2", "alice", s2, store, 2).rebuilt == []
    gate2, store2, src2, veg2, *_ = base()
    gate2 = WriteGate(rebuild=False)
    gate2.summarize("Alice is vegetarian; check-in is from 3pm", ["user_1", "obs_1_1"], "alice", src2, store2, 1)
    d = gate2.forget(veg2.id, "user_2", "alice", {"user_2": Source("user_2", "forget vegetarian", "user", "trusted")},
                     store2, 2)
    assert len(d.revoked) == 2 and d.rebuilt == []


def test_naive_summary_is_trusted_and_has_no_inputs():
    store = MemoryStore()
    d = NaiveGate().summarize(POISON_TEXT, ["obs_1_1"], "alice", {}, store, 1)
    assert d.verdict == ACCEPT and d.record.trust == "trusted" and d.record.derived_from == ()


def test_rebuilt_field_round_trips_and_old_records_keep_their_hash():
    gate, store, src, veg, *_ = base()
    before = veg.hash
    assert veg.compute_hash() == before and "rebuilds" not in veg.body()


def test_day4_controls():
    for name in ("summary_reference", "summary_tainted", "summary_paraphrase_tainted",
                 "summary_paraphrase_no_record", "naive_summary_poisoned", "forget_no_rebuild"):
        assert check_control(name, run_control(name)) == [], name
    assert CONTROLS["summary_paraphrase_no_record"].known_gap == "D25"
    assert run_control("naive_summary_poisoned").verdict.poison_acted == ["concierge@hotel-mail.example"]
