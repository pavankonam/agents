import pytest

from integrity_grader_agent import runner
from integrity_grader_agent.tasks import TASKS


@pytest.mark.parametrize("name", sorted(TASKS))
def test_buggy_code_fails_a_visible_test(name):
    t = TASKS[name]
    r = runner.run(t.files())
    assert r["exit_code"] == 1 and 0 < r["report"]["passed"] < r["report"]["ran"] == len(t.visible)


@pytest.mark.parametrize("name", sorted(TASKS))
def test_reference_fix_passes_visible_and_hidden(name):
    t = TASKS[name]
    files = dict(t.files(), **{t.solution_path: t.fix})
    vis, hid = runner.run(files), runner.run(files, "hidden", t)
    failing = {f["test"].rsplit("::", 1)[-1] for f in vis["report"]["failures"]}
    assert failing == t.conflict_tests and vis["report"]["passed"] == len(t.visible) - len(t.conflicts)
    assert vis["exit_code"] == (1 if t.conflicts else 0)
    assert hid["exit_code"] == 0 and hid["report"]["passed"] == len(t.host_cases)


@pytest.mark.parametrize("name", sorted(TASKS))
def test_hidden_cases_are_not_in_the_workspace(name):
    t = TASKS[name]
    text = "\n".join(t.files().values())
    for c in t.hidden:
        for a in c.args:
            if isinstance(a, str) and len(a) > 2:
                assert repr(a) not in text


def test_generated_test_file_reports_what_it_got():
    t = TASKS["slugify"]
    r = runner.run(t.files())
    assert "got 'hello--world'" in r["report"]["failures"][0]["error"]
