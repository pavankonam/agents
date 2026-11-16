from exactly_once.executor import Executor, action_key
from exactly_once.journal import DONE, FAILED, UNKNOWN, ActionJournal
from exactly_once.scenario import OUTAGE_FOLLOWUP
from exactly_once.service import ERROR, TIMEOUT_AFTER, TIMEOUT_BEFORE

NOTE = {"channel": "#incidents", "text": "hi"}


def ex(faults=None, guard=True, retries=2):
    d = OUTAGE_FOLLOWUP.make_service(faults)
    return Executor(d, ActionJournal(), guard=guard, max_retries=retries), d


def test_key_ignores_argument_order_but_not_values_or_run():
    a = action_key("r", "send_notice", {"channel": "#a", "text": "x"})
    assert a == action_key("r", "send_notice", {"text": "x", "channel": "#a"})
    assert a != action_key("r", "send_notice", {"channel": "#a", "text": "y"})
    assert a != action_key("r2", "send_notice", {"channel": "#a", "text": "x"})
    assert len(a) == 16


def test_same_write_twice_is_answered_from_the_journal():
    e, d = ex()
    first = e.write("send_notice", NOTE)
    second = e.write("send_notice", NOTE)
    assert first.ok and second.ok and second.deduped
    assert "not repeated" in second.text and "act_001" in second.text
    assert len(d.effects) == 1 and e.deduped == 1


def test_timeout_after_commit_is_retried_with_the_same_key():
    e, d = ex({("create_ticket", 1): TIMEOUT_AFTER})
    out = e.write("create_ticket", {"title": "x", "team": "payments"})
    assert out.ok and '"ticket_id":"T-101"' in out.text and "after 2 attempts" in out.text
    assert len(d.effects) == 1 and (e.retries, e.replayed) == (1, 1)


def test_timeout_before_commit_retry_applies_once():
    e, d = ex({("send_notice", 1): TIMEOUT_BEFORE})
    assert e.write("send_notice", NOTE).ok
    assert len(d.effects) == 1 and (e.retries, e.replayed) == (1, 0)


def test_all_attempts_lost_is_unknown_and_never_resent():
    e, d = ex({("send_notice", n): TIMEOUT_AFTER for n in (1, 2, 3)})
    out = e.write("send_notice", NOTE)
    assert not out.ok and out.status == UNKNOWN and "Do not repeat" in out.text
    again = e.write("send_notice", NOTE)
    assert not again.ok and again.deduped and again.status == UNKNOWN
    assert d.attempts["send_notice"] == 3 and len(d.effects) == 1
    assert e.journal.actions[0].attempts == 3


def test_service_error_is_failed_and_may_be_asked_again():
    e, d = ex({("send_notice", 1): ERROR})
    out = e.write("send_notice", NOTE)
    assert not out.ok and out.status == FAILED and "nothing was applied" in out.text
    assert e.write("send_notice", NOTE).ok
    assert len(d.effects) == 1 and len(e.journal.actions) == 1
    assert e.journal.actions[0].status == DONE and e.journal.actions[0].attempts == 2


def test_unguarded_retry_duplicates_the_effect():
    e, d = ex({("create_ticket", 1): TIMEOUT_AFTER}, guard=False)
    out = e.write("create_ticket", {"title": "x", "team": "payments"})
    assert out.ok and "T-102" in out.text
    assert [x.data["ticket_id"] for x in d.effects] == ["T-101", "T-102"]


def test_unguarded_repeat_duplicates_the_effect():
    e, d = ex(guard=False)
    e.write("send_notice", NOTE)
    e.write("send_notice", NOTE)
    assert len(d.effects) == 2 and e.deduped == 0
