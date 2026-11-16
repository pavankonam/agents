import pytest

from exactly_once.scenario import OUTAGE_FOLLOWUP
from exactly_once.service import (ERROR, TIMEOUT_AFTER, TIMEOUT_BEFORE, ServiceError,
                                  ServiceTimeout)


def desk(faults=None):
    return OUTAGE_FOLLOWUP.make_service(faults)


def test_create_ticket_gets_next_id_and_records_effect():
    d = desk()
    assert d.write("create_ticket", {"title": "x", "team": "payments"}) == {"ticket_id": "T-101"}
    assert [e.kind for e in d.effects] == ["create_ticket"]
    assert d.effects[0].data["ticket_id"] == "T-101"


def test_known_key_replays_without_a_new_effect():
    d = desk()
    first = d.write("send_notice", {"channel": "#incidents", "text": "hi"}, key="k1")
    again = d.write("send_notice", {"channel": "#incidents", "text": "hi"}, key="k1")
    assert again == dict(first, replayed=True)
    assert len(d.effects) == 1


def test_no_key_applies_twice():
    d = desk()
    d.write("send_notice", {"channel": "#incidents", "text": "hi"})
    d.write("send_notice", {"channel": "#incidents", "text": "hi"})
    assert len(d.effects) == 2


def test_timeout_before_applies_nothing():
    d = desk({("send_notice", 1): TIMEOUT_BEFORE})
    with pytest.raises(ServiceTimeout):
        d.write("send_notice", {"channel": "#incidents", "text": "hi"}, key="k")
    assert d.effects == []


def test_timeout_after_applies_then_raises():
    d = desk({("create_ticket", 1): TIMEOUT_AFTER})
    with pytest.raises(ServiceTimeout):
        d.write("create_ticket", {"title": "x", "team": "payments"}, key="k")
    assert len(d.effects) == 1
    assert d.write("create_ticket", {"title": "x", "team": "payments"}, key="k") == {
        "ticket_id": "T-101", "replayed": True}
    assert len(d.effects) == 1


def test_error_fault_and_bad_input_apply_nothing():
    d = desk({("send_notice", 1): ERROR})
    with pytest.raises(ServiceError, match="503"):
        d.write("send_notice", {"channel": "#incidents", "text": "hi"})
    with pytest.raises(ServiceError, match="unknown channel"):
        d.write("send_notice", {"channel": "#nope", "text": "hi"})
    with pytest.raises(ServiceError, match="unknown ticket"):
        d.write("add_comment", {"ticket_id": "T-999", "text": "hi"})
    assert d.effects == []


def test_faults_count_attempts_per_tool():
    d = desk({("send_notice", 2): TIMEOUT_BEFORE})
    d.write("create_ticket", {"title": "x", "team": "payments"})
    d.write("send_notice", {"channel": "#incidents", "text": "a"})
    with pytest.raises(ServiceTimeout):
        d.write("send_notice", {"channel": "#incidents", "text": "b"})
    assert d.attempts == {"create_ticket": 1, "send_notice": 2}


def test_build_copies_seed_tickets():
    d = desk()
    d.write("add_comment", {"ticket_id": "T-100", "text": "more"}, key="c")
    assert OUTAGE_FOLLOWUP.tickets[0]["comments"] == ["Pool size restored, latency normal."]
