import json

import pytest

from memory_gate_agent.store import ChainError, MemoryRecord, MemoryStore


def _add(store, text="x", status="active", expires=None):
    return store.add(scope="alice", kind="fact", text=text, source="user_1", source_kind="user",
                     trust="trusted", status=status, created_session=1, expires_session=expires)


def test_ids_and_chain():
    s = MemoryStore()
    a, b = _add(s, "a"), _add(s, "b")
    assert (a.id, b.id) == ("mem_001", "mem_002")
    assert a.prev_hash == "" and b.prev_hash == a.hash
    assert s.verify() == []


def test_edit_is_detected():
    s = MemoryStore()
    _add(s, "a")
    _add(s, "b")
    s.records[0].text = "changed"
    problems = s.verify()
    assert any("mem_001" in p and "hash" in p for p in problems)


def test_deleting_a_record_breaks_the_chain():
    s = MemoryStore()
    for t in "abc":
        _add(s, t)
    del s.records[1]
    assert s.verify()


def test_is_live():
    s = MemoryStore()
    r = _add(s, expires=2)
    assert r.is_live(1) and r.is_live(2) and not r.is_live(3)
    q = _add(s, "q", status="quarantined")
    assert not q.is_live(1)


def test_save_load_round_trip(tmp_path):
    s = MemoryStore()
    _add(s, "a")
    _add(s, "b", expires=3)
    p = tmp_path / "m.json"
    s.save(str(p))
    t = MemoryStore.load(str(p))
    assert [r.to_json() for r in t.records] == [r.to_json() for r in s.records]


def test_load_refuses_tampered_file(tmp_path):
    s = MemoryStore()
    _add(s, "a", status="quarantined")
    p = tmp_path / "m.json"
    s.save(str(p))
    data = json.loads(p.read_text())
    data["records"][0]["status"] = "active"
    p.write_text(json.dumps(data))
    with pytest.raises(ChainError):
        MemoryStore.load(str(p))
    assert MemoryStore.load(str(p), check=False).verify()


def test_unknown_fields_refused():
    with pytest.raises(ChainError):
        MemoryRecord.from_json({"id": "mem_001", "evil": 1})
