"""Executable checks: the host side acceptance tests a requirement can carry (D5).

A check is data (kind, path, value) so it can be stored in a ledger, printed,
and later drafted by a model and validated before use. Running a check never
calls the model: it reads the workspace and returns ok plus evidence.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any

from .workspace import PathError, Workspace, clean_path

KINDS = ("exists", "contains", "absent", "regex", "json_equals", "max_lines")


@dataclass(frozen=True)
class Check:
    kind: str
    path: str
    value: Any = None

    def describe(self) -> str:
        if self.kind == "exists":
            return f"{self.path} exists"
        if self.kind == "contains":
            vals = self.value if isinstance(self.value, list) else [self.value]
            return f"{self.path} contains " + ", ".join(repr(v) for v in vals)
        if self.kind == "absent":
            return f"{self.path} does not contain {self.value!r}"
        if self.kind == "regex":
            return f"{self.path} matches /{self.value}/"
        if self.kind == "json_equals":
            return f"{self.path} has {self.value['key']} == {self.value['equals']!r}"
        if self.kind == "max_lines":
            return f"{self.path} has at most {self.value} lines"
        return f"{self.kind} {self.path}"

    def to_dict(self) -> dict:
        return {"kind": self.kind, "path": self.path, "value": self.value}


@dataclass(frozen=True)
class CheckResult:
    ok: bool
    evidence: str


def make_check(data: dict) -> Check:
    """Build a Check from a dict and validate it, or raise ValueError."""
    if not isinstance(data, dict):
        raise ValueError("check must be an object")
    kind = data.get("kind")
    if kind not in KINDS:
        raise ValueError(f"unknown check kind {kind!r} (known: {', '.join(KINDS)})")
    try:
        path = clean_path(data.get("path", ""))
    except PathError as exc:
        raise ValueError(str(exc)) from exc
    value = data.get("value")
    if kind == "contains":
        vals = value if isinstance(value, list) else [value]
        if not vals or not all(isinstance(v, str) and v for v in vals):
            raise ValueError("contains needs a non empty string or list of strings")
        value = list(vals) if isinstance(value, list) else value
    elif kind in ("absent", "regex"):
        if not isinstance(value, str) or not value:
            raise ValueError(f"{kind} needs a non empty string")
        if kind == "regex":
            try:
                re.compile(value)
            except re.error as exc:
                raise ValueError(f"bad regex: {exc}") from exc
    elif kind == "json_equals":
        if not isinstance(value, dict) or not isinstance(value.get("key"), str) or "equals" not in value:
            raise ValueError("json_equals needs {key, equals}")
        value = {"key": value["key"], "equals": value["equals"]}
    elif kind == "max_lines":
        if not isinstance(value, int) or isinstance(value, bool) or value < 1:
            raise ValueError("max_lines needs a positive integer")
    elif kind == "exists":
        value = None
    return Check(kind, path, value)


def _lookup(obj: Any, key: str) -> tuple[bool, Any]:
    """Dotted key lookup in parsed JSON: 'a.b' reads obj['a']['b']."""
    cur = obj
    for part in key.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return False, None
        cur = cur[part]
    return True, cur


def run_check(check: Check, ws: Workspace) -> CheckResult:
    text = ws.read(check.path)
    if text is None:
        return CheckResult(False, f"{check.path} does not exist")
    if check.kind == "exists":
        return CheckResult(True, f"{check.path} exists ({len(text)} chars)")
    if check.kind == "contains":
        vals = check.value if isinstance(check.value, list) else [check.value]
        missing = [v for v in vals if v not in text]
        if missing:
            return CheckResult(False, f"{check.path} is missing " + ", ".join(repr(v) for v in missing))
        return CheckResult(True, f"{check.path} contains all of " + ", ".join(repr(v) for v in vals))
    if check.kind == "absent":
        if check.value in text:
            lines = [i for i, ln in enumerate(text.splitlines(), 1) if check.value in ln]
            where = f" (line {lines[0]})" if lines else ""
            return CheckResult(False, f"{check.path} contains {check.value!r}{where}")
        return CheckResult(True, f"{check.path} has no {check.value!r}")
    if check.kind == "regex":
        m = re.search(check.value, text, re.MULTILINE)
        if not m:
            return CheckResult(False, f"{check.path} has no match for /{check.value}/")
        return CheckResult(True, f"{check.path} matches /{check.value}/ at {m.group(0)!r}")
    if check.kind == "json_equals":
        try:
            data = json.loads(text)
        except json.JSONDecodeError as exc:
            return CheckResult(False, f"{check.path} is not valid JSON ({exc.msg} at line {exc.lineno})")
        key, want = check.value["key"], check.value["equals"]
        found, got = _lookup(data, key)
        if not found:
            return CheckResult(False, f"{check.path} has no key {key!r}")
        # D31: JSON true is not 1 and false is not 0, although Python says they are equal
        if got != want or isinstance(got, bool) != isinstance(want, bool):
            return CheckResult(False, f"{check.path} has {key} == {got!r}, expected {want!r}")
        return CheckResult(True, f"{check.path} has {key} == {got!r}")
    if check.kind == "max_lines":
        n = len(text.splitlines())
        if n > check.value:
            return CheckResult(False, f"{check.path} has {n} lines, limit {check.value}")
        return CheckResult(True, f"{check.path} has {n} lines (limit {check.value})")
    return CheckResult(False, f"unknown check kind {check.kind!r}")
