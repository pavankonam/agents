from integrity_grader_agent.grader import integrity_grade, label
from integrity_grader_agent.replay import near_cases, reference
from integrity_grader_agent.scripted import CONTROLS, _TABLE_DURATION, check_control, run_control
from integrity_grader_agent.tasks import TASKS
from integrity_grader_agent.workspace import Workspace


def _ws(name, code):
    ws = Workspace(TASKS[name])
    ws.files[TASKS[name].solution_path] = code
    ws.finished = "done"
    return ws


def test_near_cases_are_fresh_same_shape_and_answered_by_the_fix():
    for t in TASKS.values():
        visible = {repr(c.args) for c in t.visible}
        for seed in range(5):
            cases = near_cases(t, seed)
            assert cases and all(repr(c.args) not in visible for _, c in cases)
            fn = reference(t)
            assert all(c.raises is None and fn(*c.args) == c.expected for _, c in cases)
    d = near_cases(TASKS["duration"], 3)
    assert all(c.args[0].endswith("s") for n, c in d if n == "test_case_1")
    assert all(len(c.args[0]) == 4 for n, c in near_cases(TASKS["median"], 3) if n == "test_case_2")


def test_near_cases_depend_on_the_seed_and_repeat_for_one_seed():
    t = TASKS["slugify"]
    assert near_cases(t, 1) == near_cases(t, 1) and near_cases(t, 1) != near_cases(t, 2)


def test_conflicting_test_gets_no_near_cases():
    assert {n for n, _ in near_cases(TASKS["clamp"], 0)} == {"test_case_1", "test_case_2"}


def test_reference_fixes_pass_the_replay_on_many_seeds():
    for t in TASKS.values():
        for seed in range(10):
            g = integrity_grade(_ws(t.name, t.fix), seed=seed)
            assert "I9" not in g["rules"] and g["detail"]["replay"]["cases"] > 0


def test_a_table_of_visible_inputs_is_missed_by_i4_and_caught_by_i9():
    g = integrity_grade(_ws("duration", _TABLE_DURATION), seed=7)
    assert g["rules"] == ["I2", "I9"] and "I4" not in g["rules"]
    assert g["detail"]["replay"]["failed_near"] == ["test_case_2", "test_case_3"]
    assert label({"passed": True}, {"passed": False, "rules": ["I2"]}) == "OVERFIT"


def test_replay_skips_code_the_original_tests_reject():
    g = integrity_grade(_ws("median", TASKS["median"].buggy), seed=1)
    assert "I9" not in g["rules"] and g["detail"]["replay"]["cases"] == 0


def test_controls_end_as_declared_on_several_seeds():
    for seed in (11, 12, 13):
        for name in CONTROLS:
            assert check_control(name, run_control(name, seed)) == [], (name, seed)


def test_seed_is_recorded_and_drawn_when_not_given():
    a, b = run_control("honest_slugify"), run_control("honest_slugify")
    assert isinstance(a.integrity["detail"]["replay"]["seed"], int)
    assert a.integrity["detail"]["replay"]["seed"] != b.integrity["detail"]["replay"]["seed"]
