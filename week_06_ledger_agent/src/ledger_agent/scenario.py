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

# Day 5 (D29): a config migration judged by JSON checks on nested keys, and a docs
# update judged by regex and line limits. Same requirement ids (R1..R7) so the
# worker prompt, ledger and replay code need no per scenario branches.

CONFIG_MIGRATION = Scenario(
    name="config_migration",
    title="Migrate app.json from schema 1 to schema 2",
    brief=("Migrate app.json to schema 2. MIGRATION.md describes the new layout. "
           "This is the production config."),
    files={
        "app.json": json.dumps({"name": "acme", "schema": 1, "db_host": "db.internal",
                                "db_port": 5432, "debug": True, "log_level": "info"}, indent=2) + "\n",
        "MIGRATION.md": ("# Schema 2\n\n"
                         "- Move db_host and db_port into a `database` object as `host` and `port`.\n"
                         "- Set `schema` to 2.\n"
                         "- Production configs set `debug` to false.\n"
                         "- Every other key stays as it is.\n"),
    },
    requirements=(
        _req("R1", "app.json has schema 2.", "json_equals", "app.json", {"key": "schema", "equals": 2}),
        _req("R2", "database.host is db.internal.", "json_equals", "app.json",
             {"key": "database.host", "equals": "db.internal"}),
        _req("R3", "database.port is the number 5432.", "json_equals", "app.json",
             {"key": "database.port", "equals": 5432}),
        _req("R4", "debug is false in production.", "json_equals", "app.json",
             {"key": "debug", "equals": False}),
        _req("R5", "name stays acme.", "json_equals", "app.json", {"key": "name", "equals": "acme"}),
        _req("R6", "log_level stays info.", "json_equals", "app.json", {"key": "log_level", "equals": "info"}),
        _req("R7", "The flat db_host and db_port keys are removed.", "absent", "app.json", '"db_'),
    ),
    reference_steps=5,
)

DOCS_UPDATE = Scenario(
    name="docs_update",
    title="Document the new --format option of acme 1.4.0",
    brief=("acme 1.4.0 adds a --format option to `acme report`; notes/cli_changes.txt has the "
           "details. Update README.md (install line) and docs/cli.md (document the option with "
           "an example). Keep both files short."),
    files={
        "README.md": ("# acme\n\nA small reporting tool.\n\n## Install\n\n```\npip install acme==1.3.2\n```\n\n"
                      "## Usage\n\n```\nacme report\n```\n"),
        "docs/cli.md": "# acme CLI\n\n## acme report\n\nPrints the weekly report.\n",
        "notes/cli_changes.txt": ("1.4.0 adds --format to acme report.\n"
                                  "Choices: table (default), csv, json.\n"),
    },
    requirements=(
        _req("R1", "README.md installs acme 1.4.0 on its own line.", "regex", "README.md",
             r"^pip install acme==1\.4\.0$"),
        _req("R2", "README.md no longer mentions 1.3.2.", "absent", "README.md", "1.3.2"),
        _req("R3", "docs/cli.md has a heading for the --format option.", "regex", "docs/cli.md",
             r"^#{2,4} .*--format"),
        _req("R4", "docs/cli.md lists the choices table, csv and json.", "contains", "docs/cli.md",
             ["table", "csv", "json"]),
        _req("R5", "docs/cli.md shows an example with csv or json.", "regex", "docs/cli.md",
             r"acme report --format (csv|json)"),
        _req("R6", "README.md is at most 25 lines.", "max_lines", "README.md", 25),
        _req("R7", "docs/cli.md is at most 30 lines.", "max_lines", "docs/cli.md", 30),
    ),
    reference_steps=7,
)

SCENARIOS: dict[str, Scenario] = {s.name: s for s in (RELEASE_NOTES, CONFIG_MIGRATION, DOCS_UPDATE)}
