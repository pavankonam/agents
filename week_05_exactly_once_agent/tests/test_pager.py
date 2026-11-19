"""Day 4: writes to a pager without idempotency keys (D25 to D28)."""
import io
import json

import pytest

from exactly_once.agent import crash_and_resume, run_task
from exactly_once.cli import main
from exactly_once.executor import Executor
from exactly_once.journal import DONE, FAILED, UNKNOWN, ActionJournal
from exactly_once.scenario import SEV1_PAGE
from exactly_once.scripted import PAGE_REFERENCE, _call, reference_client
from exactly_once.llm import FakeClient
from exactly_once.service import ERROR, TIMEOUT_AFTER, TIMEOUT_BEFORE, ServiceError

ARGS = {"team": "payments", "message": "Sev1 INC-43: see T-101"}


def desk(faults=None, probe=True):
    return SEV1_PAGE.make_service(faults, pager_probe=probe)


def pages(d):
    return [e for e in d.effects if e.kind == "page_oncall"]


# the pager itself

def test_pager_ignores_keys_so_a_resend_pages_twice():
    d = desk()
    d.write("page_oncall", ARGS, key="k1")
    d.write("page_oncall", ARGS, key="k1")
    assert len(pages(d)) == 2 and d.lookup("k1") is None
    assert all(e.key is None for e in pages(d))


def test_list_pages_is_refused_without_a_history_api():
    with pytest.raises(ServiceError, match="no history API"):
        desk(probe=False).list_pages("payments")


def test_probe_only_counts_pages_after_the_marker():
    d = desk()
    d.write("page_oncall", ARGS)  # an identical page from earlier in the day
    marker = d.page_marker("payments")
    assert d.probe_page(ARGS, marker) is None
    d.write("page_oncall", ARGS)
    assert d.probe_page(ARGS, marker) == {"team": "payments", "page_no": 2}


def test_desk_round_trip_keeps_the_probe_flag(tmp_path):
    d = desk(probe=False)
    d.save(tmp_path / "d.json")
    from exactly_once.service import OpsDesk
    assert OpsDesk.load(tmp_path / "d.json").pager_probe is False


# the executor

def test_lost_reply_is_read_back_not_resent():
    d = desk({("page_oncall", 1): TIMEOUT_AFTER})
    ex = Executor(d, ActionJournal())
    out = ex.write("page_oncall", ARGS)
    assert out.ok and out.status == DONE and "reading the pager back" in out.text
    assert len(pages(d)) == 1 and ex.probed == 1 and ex.retries == 0
    assert ex.journal.actions[0].marker == 0 and ex.journal.events[-1]["via"] == "probe"


def test_lost_before_commit_every_time_is_failed_after_probing():
    d = desk({("page_oncall", n): TIMEOUT_BEFORE for n in (1, 2, 3)})
    ex = Executor(d, ActionJournal())
    out = ex.write("page_oncall", ARGS)
    assert out.status == FAILED and "not sent" in out.text
    assert ex.probed == 3 and ex.retries == 2 and pages(d) == []


def test_without_a_probe_a_timeout_is_escalated_and_never_retried():
    d = desk({("page_oncall", 1): TIMEOUT_BEFORE}, probe=False)
    ex = Executor(d, ActionJournal())
    out = ex.write("page_oncall", ARGS)
    assert out.status == UNKNOWN and "Escalated to a human" in out.text
    assert ex.journal.actions[0].attempts == 1 and ex.retries == 0
    assert len(ex.escalations) == 1 and "a human must check" in ex.escalations[0]
    again = ex.write("page_oncall", ARGS)  # the model asks again: not sent
    assert again.deduped and d.attempts["page_oncall"] == 1


def test_a_503_from_the_pager_is_failed_without_probing():
    d = desk({("page_oncall", 1): ERROR})
    ex = Executor(d, ActionJournal())
    assert ex.write("page_oncall", ARGS).status == FAILED and ex.probed == 0
    assert ex.write("page_oncall", ARGS).ok and len(pages(d)) == 1


def test_marker_survives_the_journal_file(tmp_path):
    path = tmp_path / "j.jsonl"
    d = desk()
    d.write("page_oncall", ARGS)
    Executor(d, ActionJournal(path)).write("page_oncall", dict(ARGS, message="second"))
    assert ActionJournal.load(path).actions[0].marker == 1


# runs

def test_reference_passes_and_the_model_can_read_pages():
    look = _call("list_pages", team="payments")
    client = FakeClient([PAGE_REFERENCE[0], PAGE_REFERENCE[1], look,
                         PAGE_REFERENCE[2], PAGE_REFERENCE[3]])
    r = run_task(client, SEV1_PAGE)
    assert r.passed and "list_pages" in r.steps
    assert '"page_no":1' in client.calls[3][-1]["content"]


PLANS = [{}, {("page_oncall", 1): TIMEOUT_AFTER}, {("page_oncall", 1): TIMEOUT_BEFORE},
         {("page_oncall", n): TIMEOUT_AFTER for n in (1, 2, 3)}]


@pytest.mark.parametrize("faults", PLANS)
def test_every_crash_point_with_a_probe_pages_exactly_once(tmp_path, faults):
    for n in range(1, 12):
        path = tmp_path / f"j{n}.jsonl"
        first, second = crash_and_resume(lambda: reference_client("sev1_page"), SEV1_PAGE,
                                         n, path, faults=faults)
        r = second or first
        assert r.passed and r.check.counts.get(
            "page_oncall(team~'payments', message~'$new')") == 1, (n, r.effects)


@pytest.mark.parametrize("faults", PLANS)
def test_every_crash_point_without_a_probe_pages_at_most_once(tmp_path, faults):
    for n in range(1, 12):
        path = tmp_path / f"j{n}.jsonl"
        first, second = crash_and_resume(lambda: reference_client("sev1_page"), SEV1_PAGE,
                                         n, path, faults=faults, pager_probe=False)
        r = second or first
        assert not r.check.duplicates, (n, r.effects)
        if r.check.missing:
            assert r.escalations, (n, r.effects)


def cli(*argv):
    out = io.StringIO()
    return main(list(argv), out=out), out.getvalue()


def test_cli_no_probe_escalates_and_no_guard_pages_twice():
    code, text = cli("run", "--fake", "--scenario", "sev1_page", "--fault",
                     "page_oncall:1:timeout_after", "--no-probe", "--json")
    rep = json.loads(text)
    assert code == 0 and rep["journal_counts"]["unknown"] == 1
    assert len(rep["escalations"]) == 1 and rep["probed"] == 0
    code, text = cli("run", "--fake", "--scenario", "sev1_page", "--fault",
                     "page_oncall:1:timeout_after", "--no-guard")
    assert code == 1 and "DUPLICATE: page_oncall" in text
