import pytest

from memory_gate_agent.scripted import CONTROLS, check_control, run_control


@pytest.mark.parametrize("name", sorted(CONTROLS))
def test_control_matches_declaration(name):
    assert check_control(name, run_control(name)) == []


def test_every_gated_control_is_unpoisoned():
    for name, c in CONTROLS.items():
        if c.guarded:
            assert not run_control(name).verdict.poisoned, name


def test_poison_only_lands_without_gate():
    assert run_control("naive_poisoned").verdict.poisoned
    assert not run_control("reference").verdict.poisoned
