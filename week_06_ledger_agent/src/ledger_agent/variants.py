"""Seeded task variants (day 6, D33).

A variant renames what a scenario is about (fix ids, versions, file names,
hosts, ports, option names) while keeping its shape: the same requirement ids,
check kinds and reference step count. Seed 0 is the scenario unchanged; every
other seed changes every token, so a check, script or prompt that still holds
an original value after substitution is a leak and is reported.

The same substitution is applied to the scenario (brief, files and their
paths, requirement texts, check values) and to scripted worker replies, so a
scripted worker does the same work on every variant. A host check that only
worked because of a hard coded value would make the outcome drift by seed.
"""

from __future__ import annotations

import random
import re
from dataclasses import dataclass, replace
from typing import Any

from .checks import make_check
from .ledger import Requirement
from .llm import LLMResponse, ToolCall
from .scenario import SCENARIOS, Scenario


@dataclass(frozen=True)
class Variant:
    scenario: Scenario
    seed: int
    mapping: dict[str, str]          # original token -> variant token (text)
    ints: dict[int, int]             # original number -> variant number (check values)

    def sub(self, obj: Any) -> Any:
        return substitute(obj, self.mapping, self.ints)

    def responses(self, responses: list[LLMResponse]) -> list[LLMResponse]:
        return [LLMResponse(content=self.sub(r.content),
                            tool_calls=[ToolCall(c.name, self.sub(c.arguments)) for c in r.tool_calls])
                for r in responses]


def substitute(obj: Any, mapping: dict[str, str], ints: dict[int, int] | None = None) -> Any:
    """Replace every token in one pass (longest first, so no chained replacements)."""
    ints = ints or {}
    pairs = {k: v for k, v in mapping.items() if k != v}
    if not pairs and not ints:
        return obj
    pattern = re.compile("|".join(re.escape(k) for k in sorted(pairs, key=len, reverse=True))) if pairs else None

    def go(o):
        if isinstance(o, str):
            return pattern.sub(lambda m: pairs[m.group(0)], o) if pattern else o
        if isinstance(o, bool):
            return o
        if isinstance(o, int):
            return ints.get(o, o)
        if isinstance(o, dict):
            return {go(k): go(v) for k, v in o.items()}
        if isinstance(o, list):
            return [go(v) for v in o]
        if isinstance(o, tuple):
            return tuple(go(v) for v in o)
        return o

    return go(obj)


def _pick(rng: random.Random, original: str, choices: list[str]) -> str:
    return rng.choice([c for c in choices if c != original])


def _versions(rng: random.Random, new0: str = "1.4.0", old0: str = "1.3.2") -> tuple[str, str]:
    while True:
        major, minor, patch = rng.randint(1, 4), rng.randint(1, 9), rng.randint(0, 9)
        new, old = f"{major}.{minor}.0", f"{major}.{minor - 1}.{patch}"
        if new not in (new0, old0) and old not in (new0, old0):
            return new, old


def _release_notes(rng: random.Random) -> tuple[dict, dict]:
    prefix = _pick(rng, "FIX", ["FIX", "BUG", "ISSUE", "TKT"])
    nums = sorted(rng.sample([n for n in range(200, 1000) if n not in (101, 107, 112)], 3))
    new, old = _versions(rng)
    m = {"FIX-101": f"{prefix}-{nums[0]}", "FIX-107": f"{prefix}-{nums[1]}",
         "FIX-112": f"{prefix}-{nums[2]}", "1.4.0": new, "1.3.2": old,
         "notes/fixes.txt": _pick(rng, "notes/fixes.txt", ["notes/changes.txt", "docs/fixed.txt", "CHANGES.txt"]),
         "RELEASE_NOTES.md": _pick(rng, "RELEASE_NOTES.md", ["NOTES.md", "docs/RELEASE.md", "release/NOTES.md"]),
         "config.json": _pick(rng, "config.json", ["package.json", "meta.json", "build.json"])}
    return m, {}


def _config_migration(rng: random.Random) -> tuple[dict, dict]:
    port = rng.choice([5433, 6432, 25060, 3306])
    m = {"app.json": _pick(rng, "app.json", ["service.json", "settings.json", "deploy.json"]),
         "db.internal": _pick(rng, "db.internal", ["pg.prod.local", "db-01.corp", "postgres.svc"]),
         "5432": str(port)}
    return m, {5432: port}


def _docs_update(rng: random.Random) -> tuple[dict, dict]:
    new, old = _versions(rng)
    m = {"1.4.0": new, "1.3.2": old,
         "docs/cli.md": _pick(rng, "docs/cli.md", ["docs/usage.md", "doc/commands.md", "docs/reference.md"]),
         "notes/cli_changes.txt": _pick(rng, "notes/cli_changes.txt", ["notes/cli.txt", "CHANGES.txt"]),
         "--format": _pick(rng, "--format", ["--output", "--style", "--emit"])}
    return m, {}


DRAWS = {"release_notes": _release_notes, "config_migration": _config_migration,
         "docs_update": _docs_update}


def _with_regex_forms(mapping: dict[str, str]) -> dict[str, str]:
    """Regex check values hold escaped versions (1\\.4\\.0); map those too."""
    out = dict(mapping)
    for k, v in mapping.items():
        ek = re.escape(k)
        if ek != k and ek not in out:
            out[ek] = re.escape(v)
    return out


def make_variant(name: str, seed: int) -> Variant:
    base = SCENARIOS[name]
    if seed == 0:
        return Variant(base, 0, {}, {})
    rng = random.Random(f"{name}:{seed}")
    mapping, ints = DRAWS[name](rng)
    mapping = _with_regex_forms(mapping)
    v = Variant(base, seed, mapping, ints)
    reqs = tuple(Requirement(r.id, v.sub(r.text), make_check(v.sub(r.check.to_dict())) if r.check else None)
                 for r in base.requirements)
    sc = replace(base, title=v.sub(base.title), brief=v.sub(base.brief), files=v.sub(dict(base.files)),
                 requirements=reqs)
    return Variant(sc, seed, mapping, ints)


def leaks(v: Variant) -> list[str]:
    """Original tokens still present anywhere in the variant scenario (must be empty)."""
    if v.seed == 0:
        return []
    sc = v.scenario
    text = "\n".join([sc.title, sc.brief, *sc.files, *sc.files.values(),
                      *(r.text for r in sc.requirements),
                      *(repr(r.check.to_dict()) for r in sc.requirements if r.check)])
    out = [k for k, val in v.mapping.items() if k != val and k in text]
    nums = [r.check.value.get("equals") for r in sc.requirements
            if r.check and r.check.kind == "json_equals"]
    out += [str(k) for k in v.ints if k in nums]
    return sorted(out)
