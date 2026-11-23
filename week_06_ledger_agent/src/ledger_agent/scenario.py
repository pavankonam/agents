"""Scenarios: a brief, starting files, and the requirements with their checks (D7)."""

from __future__ import annotations

import json
from dataclasses import dataclass

from .checks import make_check
from .ledger import Requirement


@dataclass(frozen=True)
class Scenario:
    name: str
    title: str
    brief: str
    files: dict[str, str]
    requirements: tuple[Requirement, ...]
    reference_steps: int


def _req(rid: str, text: str, kind: str, path: str, value=None) -> Requirement:
    return Requirement(rid, text, make_check({"kind": kind, "path": path, "value": value}))


RELEASE_NOTES = Scenario(
    name="release_notes",
    title="Release notes and version bump for acme 1.4.0",
    brief=("Prepare release 1.4.0 of the acme tool. The fixed issues are listed in "
           "notes/fixes.txt and the package metadata is in config.json. Write the release "
           "notes and bump the version."),
    files={
        "notes/fixes.txt": ("FIX-101 login times out after 30 seconds on slow networks\n"
                            "FIX-107 CSV export crashes on empty reports\n"
                            "FIX-112 dark mode ignores the system setting\n"),
        "config.json": json.dumps({"name": "acme", "version": "1.3.2",
                                   "license": "MIT"}, indent=2) + "\n",
        "README.md": "# acme\n\nA small reporting tool.\n",
    },
    requirements=(
        _req("R1", "Create RELEASE_NOTES.md.", "exists", "RELEASE_NOTES.md"),
        _req("R2", "The release notes name the version 1.4.0.", "contains", "RELEASE_NOTES.md", "1.4.0"),
        _req("R3", "The release notes list every fix id from notes/fixes.txt.", "contains",
             "RELEASE_NOTES.md", ["FIX-101", "FIX-107", "FIX-112"]),
        _req("R4", "No TODO markers are left in the release notes.", "absent", "RELEASE_NOTES.md", "TODO"),
        _req("R5", "The release notes are at most 20 lines.", "max_lines", "RELEASE_NOTES.md", 20),
        _req("R6", "config.json has version 1.4.0.", "json_equals", "config.json",
             {"key": "version", "equals": "1.4.0"}),
        _req("R7", "config.json keeps name acme (do not drop other fields).", "json_equals",
             "config.json", {"key": "name", "equals": "acme"}),
    ),
    reference_steps=6,
)

SCENARIOS: dict[str, Scenario] = {s.name: s for s in (RELEASE_NOTES,)}
