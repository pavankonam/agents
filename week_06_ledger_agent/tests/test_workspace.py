import pytest

from ledger_agent.workspace import MAX_FILE_CHARS, PathError, Workspace, clean_path


@pytest.mark.parametrize("bad", ["", "  ", "/etc/passwd", "../x", "a/../../x", "a//b", "~/x", "C:/x", "a/./b"])
def test_bad_paths_are_refused(bad):
    with pytest.raises(PathError):
        clean_path(bad)


def test_paths_are_normalised():
    assert clean_path("./notes/a.txt ") == "notes/a.txt"
    assert clean_path("notes\\a.txt") == "notes/a.txt"


def test_write_read_list_and_log():
    ws = Workspace.from_files({"a.txt": "1"})
    ws.write("./b/c.md", "hi")
    assert ws.list() == ["a.txt", "b/c.md"]
    assert ws.read("b/c.md") == "hi"
    assert ws.read("missing") is None
    assert ws.writes == [("b/c.md", 2)]


def test_too_long_and_non_string_content():
    ws = Workspace()
    with pytest.raises(PathError):
        ws.write("x", "a" * (MAX_FILE_CHARS + 1))
    with pytest.raises(PathError):
        ws.write("x", 5)
    assert ws.files == {}


def test_copy_is_independent():
    ws = Workspace.from_files({"a": "1"})
    cp = ws.copy()
    cp.write("a", "2")
    assert ws.read("a") == "1"
