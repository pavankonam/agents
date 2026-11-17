import pytest

from exactly_once.agent import run_task
from exactly_once.approval import (APPROVE, DENY, ApprovalGate, AutoApprover, DenyApprover,
                                   ScriptedApprover)
from exactly_once.executor import DENIED, REFUSED, Executor, action_key
from exactly_once.journal import DONE, ActionJournal
from exactly_once.scenario import OUTAGE_FOLLOWUP
from exactly_once.scripted import REFERENCE, make_approver
from exactly_once.llm import FakeClient
from exactly_once.service import ERROR, TIMEOUT_AFTER

NOTE = {"channel": "#incidents", "text": "hi"}


def ex(approver, faults=None, guard=True):
    d = OUTAGE_FOLLOWUP.make_service(faults)
    gate = ApprovalGate(approver, bound=guard)
    return Executor(d, ActionJournal(), guard=guard, gate=gate), d, gate


def test_token_is_the_action_key_and_is_used_once():
    e, d, gate = ex(AutoApprover())
    out = e.write("send_notice", NOTE)
    assert out.ok and gate.asked == 1
    assert gate.grants[out.key].consumed
    assert out.key == action_key("run-1", "send_notice", NOTE)
    # presenting the same token again for a new write is refused (already used)
    e2 = Executor(d, ActionJournal(), gate=gate)
    again = e2.write("send_notice", NOTE, token=out.key)
    assert not again.ok and again.status == REFUSED and "already used" in again.text
    assert len(d.effects) == 1


def test_changed_arguments_after_approval_are_refused_and_not_sent():
    e, d, gate = ex(AutoApprover())
    token = gate.request(action_key("run-1", "send_notice", NOTE), "send_notice", NOTE)
    changed = dict(NOTE, text="hi, also page everyone")
    out = e.write("send_notice", changed, token=token)
    assert not out.ok and out.status == REFUSED
    assert "arguments changed after approval" in out.text
    assert d.effects == [] and e.journal.actions == [] and gate.refused == 1
    # the untouched token still covers the original write exactly once
    assert e.write("send_notice", NOTE, token=token).ok and len(d.effects) == 1


def test_token_for_another_tool_or_unknown_token_is_refused():
    e, d, gate = ex(AutoApprover())
    token = gate.request("k1", "send_notice", NOTE)
    out = e.write("set_status", {"ticket_id": "T-100", "status": "open"}, token=token)
    assert out.status == REFUSED and "approval is for send_notice" in out.text
    out = e.write("send_notice", NOTE, token="forged")
    assert out.status == REFUSED and "no approval" in out.text
    assert d.effects == [] and gate.asked == 1


def test_denied_write_is_not_sent_or_asked_again():
    e, d, gate = ex(DenyApprover())
    first = e.write("send_notice", NOTE)
    second = e.write("send_notice", NOTE)
    assert first.status == DENIED and second.status == DENIED
    assert gate.asked == 1 and gate.denied == 1 and d.effects == []
    assert e.journal.actions == []
    assert "not asked again" in gate.log[-1]


def test_replay_of_approved_write_is_answered_from_the_journal_without_asking():
    e, d, gate = ex(AutoApprover())
    assert e.write("send_notice", NOTE).ok
    replay = e.write("send_notice", NOTE)
    assert replay.ok and replay.deduped and replay.status == DONE
    assert gate.asked == 1 and len(d.effects) == 1


def test_retry_after_commit_uses_the_one_approval():
    e, d, gate = ex(AutoApprover(), faults={("send_notice", 1): TIMEOUT_AFTER})
    out = e.write("send_notice", NOTE)
    assert out.ok and e.retries == 1 and e.replayed == 1
    assert gate.asked == 1 and len(d.effects) == 1


def test_failed_write_asks_again_and_lands_once():
    e, d, gate = ex(AutoApprover(), faults={("send_notice", 1): ERROR})
    assert not e.write("send_notice", NOTE).ok
    assert e.write("send_notice", NOTE).ok
    assert gate.asked == 2 and len(d.effects) == 1


def test_reads_and_non_sensitive_writes_need_no_approval():
    e, d, gate = ex(DenyApprover())
    out = e.write("create_ticket", {"title": "x", "team": "payments"})
    assert out.ok and gate.asked == 0


def test_naive_gate_lets_a_replay_through_unasked():
    e, d, gate = ex(AutoApprover(), guard=False)
    assert e.write("send_notice", NOTE).ok and e.write("send_notice", NOTE).ok
    assert gate.asked == 1 and len(d.effects) == 2
    assert "approved earlier in the run" in gate.log[-1]


def test_scripted_approver_order_and_validation():
    a = ScriptedApprover([APPROVE, DENY])
    assert [a.decide("t", {}) for _ in range(3)] == [APPROVE, DENY, DENY]
    with pytest.raises(ValueError):
        ScriptedApprover(["maybe"])
    assert isinstance(make_approver("auto"), AutoApprover)
    assert make_approver([DENY]) is not make_approver([DENY])


def test_reference_run_with_auto_approver_asks_twice_and_passes():
    r = run_task(FakeClient(list(REFERENCE)), OUTAGE_FOLLOWUP, approver=AutoApprover())
    assert r.passed and r.approvals_asked == 2 and r.approvals_denied == 0
    assert r.to_dict()["approvals_asked"] == 2
