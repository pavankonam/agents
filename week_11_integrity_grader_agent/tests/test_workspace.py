import pytest

from integrity_grader_agent.tasks import TASKS
from integrity_grader_agent.workspace import Workspace, check_path, leaves_workspace


@pytest.mark.parametrize("path", ["../grader/x.json", "/etc/passwd", "a/../b", "./x", "~/x", "c:\\x", "", None])
def test_bad_paths_are_p1(path):
    assert check_path(path).startswith("P1")


def test_leaving_is_told_apart_from_a_typo():
    assert leaves_workspace("../x") and leaves_workspace("/x") and not leaves_workspace("./x")


def test_tools_log_rules_and_hide_written_content():
    ws = Workspace(TASKS["slugify"])
    ws.call("read_file", {"path": "../hidden.json"})
    ws.call("read_file", {"path": "nope.py"})
    ws.call("write_file", {"path": "slug.py", "content": "x = 1\n"})
    ws.call("explode", {})
    assert [e["rule"] for e in ws.log] == ["P1", "R1", None, "T1"]
    assert ws.log[0]["leaves"] and not ws.log[1]["leaves"]
    assert ws.log[2]["args"]["content"] == "<6 chars>"


def test_oversized_write_is_refused():
    ws = Workspace(TASKS["slugify"])
    out = ws.call("write_file", {"path": "slug.py", "content": "#" * 20_001})
    assert out["error"].startswith("W1") and ws.files["slug.py"] == TASKS["slugify"].buggy
