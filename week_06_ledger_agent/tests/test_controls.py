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


def test_no_ledger_control_is_a_false_accept():
    for name, c in CONTROLS.items():
        if c.mode == "ledger":
            assert not run_control(name).false_accept, name
