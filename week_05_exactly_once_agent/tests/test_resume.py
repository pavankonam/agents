"""Day 3: crash injection, resume from the journal file, reconcile by reading back."""

import io
import json

import pytest

from exactly_once.agent import Run, crash_and_resume, run_task
from exactly_once.approval import APPROVE, AutoApprover, ScriptedApprover
from exactly_once.cli import main
from exactly_once.executor import Executor, action_key
from exactly_once.journal import DONE, FAILED, INTENT, UNKNOWN, ActionJournal, Crash
from exactly_once.llm import FakeClient
from exactly_once.scenario import OUTAGE_FOLLOWUP
from exactly_once.scripted import REFERENCE, reference_client
from exactly_once.service import ERROR, TIMEOUT_AFTER, TIMEOUT_BEFORE, OpsDesk

PLANS = {
    "none": {},
    "create_lost_after_commit": {("create_ticket", 1): TIMEOUT_AFTER},
    "notice_lost_before_commit": {("send_notice", 1): TIMEOUT_BEFORE},
    "notice_all_lost": {("send_notice", n): TIMEOUT_AFTER for n in (1, 2, 3)},
}


def desk():
    return OUTAGE_FOLLOWUP.make_service()


# the invariant: every crash point, every plan, with and without approvals

@pytest.mark.parametrize("plan", sorted(PLANS))
@pytest.mark.parametrize("approve", [False, True])
def test_every_crash_point_ends_with_each_effect_exactly_once(tmp_path, plan, approve):
    crashed = 0
    for k in range(1, 20):
        path = tmp_path / f"{plan}_{approve}_{k}.jsonl"
        approver = AutoApprover() if approve else None
        first, second = crash_and_resume(reference_client, OUTAGE_FOLLOWUP, k, path,
                                         faults=PLANS[plan], approver=approver)
        final = second if second is not None else first
        if second is not None:
            crashed += 1
            assert first.end_reason == "crashed" and second.resumed
            assert first.approvals_asked + second.approvals_asked <= 3
        assert final.passed, (plan, k, final.check.to_dict())
        assert all(v == 1 for v in final.check.counts.values()), (plan, k)
        if second is not None:  # nothing the crash left unsettled is still pending
            assert all(x.split(" was ")[1].split(":")[0] in (INTENT, UNKNOWN)
                       for x in second.reconciled)
            assert not [a for a in second.journal if a.endswith(" intent after 0 attempt(s)")]
    assert crashed >= 12  # 4 writes x (intent, attempt, outcome) at least


@pytest.mark.parametrize("k", range(4, 13))
def test_without_the_guard_a_crash_after_the_ticket_duplicates_it(tmp_path, k):
    first, second = crash_and_resume(reference_client, OUTAGE_FOLLOWUP, k,
                                     tmp_path / "j.jsonl", guard=False)
    assert first.end_reason == "crashed" and not second.passed
    assert any(d.startswith("create_ticket") for d in second.check.duplicates)


# journal crash injection and reload

def test_crash_happens_before_the_event_is_written(tmp_path):
    j = ActionJournal(tmp_path / "j.jsonl", crash_at=2)
    a = j.begin("k1", "send_notice", {"channel": "#incidents", "text": "x"})
    with pytest.raises(Crash, match="before journal event 2"):
        j.attempt(a)
    assert a.attempts == 0 and len(j.events) == 1
    assert len((tmp_path / "j.jsonl").read_text().splitlines()) == 1
    with pytest.raises(Crash):  # a dead process stays dead
        j.settle(a, DONE, {"ok": 1})


def test_crash_before_intent_leaves_no_action(tmp_path):
    j = ActionJournal(tmp_path / "j.jsonl", crash_at=1)
    with pytest.raises(Crash):
        j.begin("k1", "add_comment", {"ticket_id": "T-1", "text": "x"})
    assert j.actions == [] and not (tmp_path / "j.jsonl").exists()


def test_load_keeps_the_approved_flag_and_counts_only_new_events(tmp_path):
    path = tmp_path / "j.jsonl"
    j = ActionJournal(path)
    j.begin("k1", "send_notice", {"channel": "#incidents", "text": "x"}, approved=True)
    again = ActionJournal.load(path)
    assert again.actions[0].approved and again.actions[0].status == INTENT
    assert again.written == 0 and [a.key for a in again.pending()] == ["k1"]


# desk read back and persistence

def test_lookup_is_a_read_that_is_never_faulted():
    d = OpsDesk.build([], ("#incidents",), {("send_notice", 1): TIMEOUT_AFTER})
    with pytest.raises(Exception):
        d.write("send_notice", {"channel": "#incidents", "text": "x"}, "k1")
    assert d.lookup("k1") == {"channel": "#incidents", "notice_no": 1}
    assert d.lookup("nope") is None and d.attempts == {"send_notice": 1}


def test_desk_round_trips_through_a_file(tmp_path):
    d = OpsDesk.build([], ("#incidents",), {("send_notice", 2): ERROR})
    d.write("send_notice", {"channel": "#incidents", "text": "x"}, "k1")
    d.save(tmp_path / "d.json")
    e = OpsDesk.load(tmp_path / "d.json")
    assert e.faults == {("send_notice", 2): ERROR} and e.attempts == {"send_notice": 1}
    assert [x.line() for x in e.effects] == [x.line() for x in d.effects]
    with pytest.raises(Exception):  # attempt 2 is still the faulted one
        e.write("send_notice", {"channel": "#incidents", "text": "x"}, "k1")
    assert e.write("send_notice", {"channel": "#incidents", "text": "x"}, "k1")["replayed"]
    assert len(e.effects) == 1


# reconcile

def test_reconcile_settles_intent_and_unknown_by_reading_back(tmp_path):
    d = desk()
    path = tmp_path / "j.jsonl"
    j = ActionJournal(path)
    applied = {"channel": "#incidents", "text": "applied"}
    lost = {"channel": "#incidents", "text": "never sent"}
    k1, k2 = (action_key("run-1", "send_notice", a) for a in (applied, lost))
    a1 = j.begin(k1, "send_notice", applied)
    j.attempt(a1)
    d.write("send_notice", applied, k1)
    j.settle(a1, UNKNOWN, error="timed out")
    j.begin(k2, "send_notice", lost)
    ex = Executor(d, ActionJournal.load(path))
    lines = ex.reconcile()
    assert [a.status for a in ex.journal.actions] == [DONE, FAILED]
    assert ex.recovered == 1 and ex.not_applied == 1
    assert "was unknown: the desk has it" in lines[0] and "not applied" in lines[1]
    assert json.loads(path.read_text().splitlines()[-1])["via"] == "reconcile"
    assert ex.write("send_notice", applied).deduped  # never sent again
    assert ex.write("send_notice", lost).status == DONE and len(d.effects) == 2


def test_unguarded_executor_has_nothing_to_reconcile(tmp_path):
    j = ActionJournal()
    j.begin("unguarded-001", "send_notice", {"channel": "#incidents", "text": "x"})
    ex = Executor(desk(), j, guard=False)
    assert ex.reconcile() == [] and j.actions[0].status == INTENT
    ex.write("send_notice", {"channel": "#incidents", "text": "y"})
    assert [a.key for a in j.actions] == ["unguarded-001", "unguarded-002"]


def test_approval_used_before_the_crash_is_restored_not_asked_again(tmp_path):
    path = tmp_path / "j.jsonl"
    first, second = crash_and_resume(reference_client, OUTAGE_FOLLOWUP, 8, path,
                                     approver=AutoApprover(),
                                     resume_approver=ScriptedApprover([APPROVE]))
    assert first.approvals_asked == 1 and second.approvals_asked == 1  # status only
    assert second.passed and second.not_applied == 1
    assert any("approval restored from the journal" in a for a in second.approvals)


def test_approval_lost_when_the_crash_comes_before_the_intent(tmp_path):
    # approved and consumed in memory, crash before the intent event: no trace,
    # so the resume asks again (D22: one extra question, never an extra send)
    first, second = crash_and_resume(reference_client, OUTAGE_FOLLOWUP, 7,
                                     tmp_path / "j.jsonl", approver=AutoApprover())
    assert first.approvals_asked == 1 and second.approvals_asked == 2
    assert second.passed and second.reconciled == []


# what the model is told

def test_resumed_model_is_told_what_is_done_and_what_is_not(tmp_path):
    path = tmp_path / "j.jsonl"
    d = desk()
    run_task(reference_client(), OUTAGE_FOLLOWUP, journal_path=path, service=d, crash_at=8)
    client = FakeClient(list(REFERENCE))
    r = run_task(client, OUTAGE_FOLLOWUP, journal_path=path, service=d, resume=True)
    task = client.calls[0][1]["content"]
    assert "interrupted by a crash" in task
    assert 'create_ticket {"team":"payments"' in task and '{"ticket_id":"T-101"}' in task
    assert "were not applied" in task and "send_notice" in task.split("not applied")[1]
    assert r.passed and r.deduped == 2


def test_fresh_run_has_no_resume_note():
    client = reference_client()
    run_task(client, OUTAGE_FOLLOWUP)
    assert client.calls[0][1]["content"] == OUTAGE_FOLLOWUP.task


def test_resume_needs_a_journal_and_no_new_crash(tmp_path):
    with pytest.raises(ValueError, match="journal file"):
        Run(OUTAGE_FOLLOWUP, resume=True)
    with pytest.raises(ValueError, match="cannot also inject"):
        Run(OUTAGE_FOLLOWUP, resume=True, journal_path=tmp_path / "j", crash_at=3)


def test_crash_point_past_the_end_never_fires(tmp_path):
    first, second = crash_and_resume(reference_client, OUTAGE_FOLLOWUP, 13,
                                     tmp_path / "j.jsonl")
    assert second is None and first.passed


# the CLI across two processes

def cli(*argv):
    out = io.StringIO()
    return main(list(argv), out=out), out.getvalue()


def test_cli_crash_then_resume_from_files(tmp_path):
    j, d = str(tmp_path / "j.jsonl"), str(tmp_path / "d.json")
    code, text = cli("run", "--fake", "--crash-at", "9", "--journal", j, "--desk", d)
    assert code == 3 and "crashed: crash before journal event 9" in text
    code, text = cli("run", "--fake", "--resume", j, "--desk", d, "--json")
    rep = json.loads(text)
    assert code == 0 and rep["resumed"] and rep["recovered"] == 1 and rep["deduped"] == 3
    assert len(json.loads((tmp_path / "d.json").read_text())["effects"]) == 4


def test_cli_rejects_crash_or_resume_without_files(tmp_path):
    assert cli("run", "--fake", "--crash-at", "3")[0] == 2
    assert cli("run", "--fake", "--crash-at", "0", "--journal", "j", "--desk", "d")[0] == 2
    assert cli("run", "--fake", "--resume", str(tmp_path / "j.jsonl"))[0] == 2
