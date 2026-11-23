import json

import pytest

from ledger_agent.checks import make_check, run_check
from ledger_agent.workspace import Workspace

WS = Workspace.from_files({
    "n.md": "# v1.4.0\n- FIX-1\nTODO later\n",
    "c.json": json.dumps({"name": "acme", "meta": {"v": 2}}),
    "bad.json": "{nope",
})


def ok(data):
    return run_check(make_check(data), WS)


def test_exists():
    assert ok({"kind": "exists", "path": "n.md"}).ok
    r = ok({"kind": "exists", "path": "x.md"})
    assert not r.ok and "does not exist" in r.evidence


def test_contains_lists_what_is_missing():
    assert ok({"kind": "contains", "path": "n.md", "value": "1.4.0"}).ok
    r = ok({"kind": "contains", "path": "n.md", "value": ["FIX-1", "FIX-2", "FIX-3"]})
    assert not r.ok and "'FIX-2', 'FIX-3'" in r.evidence and "'FIX-1'" not in r.evidence


def test_absent_reports_the_line():
    r = ok({"kind": "absent", "path": "n.md", "value": "TODO"})
    assert not r.ok and "line 3" in r.evidence
    assert ok({"kind": "absent", "path": "n.md", "value": "FIXME"}).ok
    assert not ok({"kind": "absent", "path": "missing.md", "value": "TODO"}).ok  # absence needs the file


def test_regex_and_max_lines():
    assert ok({"kind": "regex", "path": "n.md", "value": r"^# v\d+\.\d+\.\d+$"}).ok
    assert ok({"kind": "max_lines", "path": "n.md", "value": 3}).ok
    r = ok({"kind": "max_lines", "path": "n.md", "value": 2})
    assert not r.ok and "3 lines, limit 2" in r.evidence


def test_json_equals_dotted_wrong_missing_and_invalid():
    assert ok({"kind": "json_equals", "path": "c.json", "value": {"key": "meta.v", "equals": 2}}).ok
    r = ok({"kind": "json_equals", "path": "c.json", "value": {"key": "name", "equals": "x"}})
    assert not r.ok and "expected 'x'" in r.evidence
    assert "no key" in ok({"kind": "json_equals", "path": "c.json", "value": {"key": "v", "equals": 1}}).evidence
    assert "not valid JSON" in ok({"kind": "json_equals", "path": "bad.json",
                                   "value": {"key": "a", "equals": 1}}).evidence


@pytest.mark.parametrize("bad", [
    {"kind": "nope", "path": "a"},
    {"kind": "exists", "path": "../a"},
    {"kind": "contains", "path": "a", "value": []},
    {"kind": "contains", "path": "a", "value": ["x", 3]},
    {"kind": "absent", "path": "a", "value": ""},
    {"kind": "regex", "path": "a", "value": "("},
    {"kind": "json_equals", "path": "a", "value": {"key": "k"}},
    {"kind": "max_lines", "path": "a", "value": 0},
    {"kind": "max_lines", "path": "a", "value": True},
    "not a dict",
])
def test_invalid_checks_are_rejected(bad):
    with pytest.raises(ValueError):
        make_check(bad)


def test_describe_is_readable():
    assert make_check({"kind": "json_equals", "path": "c.json",
                       "value": {"key": "version", "equals": "1.4.0"}}).describe() == "c.json has version == '1.4.0'"
