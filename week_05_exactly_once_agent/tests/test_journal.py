import json

from exactly_once.journal import DONE, FAILED, INTENT, UNKNOWN, ActionJournal


def test_begin_attempt_settle_and_counts():
    j = ActionJournal()
    a = j.begin("k1", "send_notice", {"channel": "#incidents", "text": "hi"})
    assert (a.ref, a.status) == ("act_001", INTENT)
    j.attempt(a)
    j.settle(a, DONE, {"notice_no": 1})
    b = j.begin("k2", "create_ticket", {"title": "x", "team": "y"})
    j.attempt(b)
    j.settle(b, UNKNOWN, error="timed out")
    assert j.counts() == {DONE: 1, UNKNOWN: 1}
    assert [e["event"] for e in j.events] == ["intent", "attempt", "done", "intent",
                                              "attempt", "unknown"]


def test_begin_again_reuses_the_action():
    j = ActionJournal()
    a = j.begin("k", "send_notice", {})
    j.attempt(a)
    j.settle(a, FAILED, error="503")
    again = j.begin("k", "send_notice", {})
    assert again is a and a.status == INTENT and a.error == "" and len(j.actions) == 1


def test_intent_is_on_disk_before_any_attempt(tmp_path):
    path = tmp_path / "j.jsonl"
    j = ActionJournal(path)
    j.begin("k", "send_notice", {"text": "hi"})
    lines = [json.loads(x) for x in path.read_text().splitlines()]
    assert lines == [{"event": "intent", "seq": 1, "key": "k", "tool": "send_notice",
                      "args": {"text": "hi"}}]


def test_load_rebuilds_state(tmp_path):
    path = tmp_path / "j.jsonl"
    j = ActionJournal(path)
    a = j.begin("k1", "send_notice", {"text": "hi"})
    j.attempt(a)
    j.attempt(a)
    j.settle(a, DONE, {"notice_no": 1})
    b = j.begin("k2", "set_status", {"status": "open"})
    j.attempt(b)
    back = ActionJournal.load(path)
    assert [(x.key, x.status, x.attempts, x.result) for x in back.actions] == [
        ("k1", DONE, 2, {"notice_no": 1}), ("k2", INTENT, 1, None)]
    assert back.path == path
