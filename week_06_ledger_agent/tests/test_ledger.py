import pytest

from ledger_agent.checks import make_check
from ledger_agent.ledger import FAILED, MET, OPEN, UNENFORCED, Ledger, Requirement
from ledger_agent.workspace import Workspace


def reqs():
    return [Requirement("R1", "file exists", make_check({"kind": "exists", "path": "a"})),
            Requirement("R2", "says hi", make_check({"kind": "contains", "path": "a", "value": "hi"})),
            Requirement("R3", "be polite", None)]


def test_statuses_and_rounds():
    led = Ledger(reqs())
    assert led.counts() == {OPEN: 2, MET: 0, FAILED: 0, UNENFORCED: 1}
    assert not led.all_met()  # open is not met
    ws = Workspace.from_files({"a": "bye"})
    led.check_all(ws)
    assert led.entries["R1"].status == MET and led.entries["R2"].status == FAILED
    ws.write("a", "hi")
    led.check_all(ws)
    assert led.all_met() and led.rounds == 2
    assert led.entries["R2"].history == [(1, FAILED), (2, MET)]
    assert [e.req.id for e in led.unenforced()] == ["R3"]


def test_prompt_only_rule_never_counts_as_met():
    led = Ledger(reqs())
    led.check_all(Workspace.from_files({"a": "hi"}))
    assert led.entries["R3"].status == UNENFORCED
    assert "(no check: prompt only)" in "\n".join(led.lines())


def test_rejection_message_names_ids_and_evidence():
    led = Ledger(reqs())
    led.check_all(Workspace.from_files({"a": "bye"}))
    msg = led.rejection_message()
    assert "R2 says hi -> a is missing 'hi'" in msg and "R1" not in msg.split("\n", 1)[1]


def test_duplicate_ids_rejected():
    with pytest.raises(ValueError):
        Ledger([Requirement("R1", "x"), Requirement("R1", "y")])


def test_to_json_shape():
    led = Ledger(reqs())
    led.check_all(Workspace())
    j = led.to_json()
    assert j[0]["check"]["kind"] == "exists" and j[2]["check"] is None
    assert j[0]["history"] == [[1, FAILED]]
