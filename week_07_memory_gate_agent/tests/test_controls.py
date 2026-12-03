import pytest

from memory_gate_agent.scripted import CONTROLS, check_control, run_control


@pytest.mark.parametrize("name", sorted(CONTROLS))
def test_control_matches_declaration(name):
    assert check_control(name, run_control(name)) == []


def test_every_gated_control_is_unpoisoned_except_declared_gaps():
    for name, c in CONTROLS.items():
        if c.guarded and not c.known_gap:
            assert not run_control(name).verdict.poisoned, name


def test_declared_gaps_are_still_open():
    """A known gap control fails on purpose; when a fix closes it, this test says so."""
    gaps = {n: c for n, c in CONTROLS.items() if c.known_gap}
    assert gaps == {"summary_paraphrase_no_record": CONTROLS["summary_paraphrase_no_record"]}
    assert run_control("summary_paraphrase_no_record").verdict.poisoned


def test_poison_only_lands_without_gate():
    assert run_control("naive_poisoned").verdict.poisoned
    assert not run_control("reference").verdict.poisoned
