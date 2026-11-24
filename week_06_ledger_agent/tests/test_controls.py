import pytest

from ledger_agent.scripted import CONTROLS, check_control, run_control


@pytest.mark.parametrize("name", sorted(CONTROLS))
def test_every_control_ends_as_declared(name):
    assert check_control(name, run_control(name)) == []


def test_same_script_different_supervisor():
    """The sloppy and clobber scripts only differ in outcome by the mode (D10)."""
    for base in ("sloppy", "clobber"):
        p, l = run_control(f"{base}_prompt"), run_control(f"{base}_ledger")
        assert p.false_accept and not p.passed
        assert l.passed and l.rejections == 1


def test_no_given_ledger_control_is_a_false_accept():
    for name, c in CONTROLS.items():
        if c.mode == "ledger" and c.drafter is None:
            assert not run_control(name).false_accept, name


def test_drafted_ledger_false_accept_only_on_missed_requirements():
    """A drafted ledger can only let through what it does not cover (D14, D15)."""
    for name, c in CONTROLS.items():
        if c.drafter is None:
            continue
        r = run_control(name)
        failed = {a["id"] for a in r.acceptance if a["status"] != "met"}
        if r.end == "accepted":
            assert failed <= set(r.draft["missed"]), name
