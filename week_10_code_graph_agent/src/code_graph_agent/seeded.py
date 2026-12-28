"""An eval over seeded repositories: files, graph and both, by shape (day 6).

Each factor of a shape is varied alone around a base shape, with three seeds per
value, so a change in a column can be read as the effect of that factor (D26).
Every repository is asked its three questions (direct callers of the leaf, its
impact through levels, direct callers of the method) under five setups:

* files: the grep-first agent with file tools only
* graph: the graph-first agent, which calls the graph tool and reads only possible callers
* graph_unused: the grep-first agent with graph tools it never calls (no hint)
* both: the grep-first agent with every hint followed (day 5's `graph_hint`)
* both_selective: the same with hints only where text search misses a line (D25)

Rows are plain dicts so they can be written as JSON lines and read back on day 7.
"""

from __future__ import annotations

import json
from dataclasses import replace

from .agent import run_scenario
from .gen import KINDS, SeededRepo, Shape, generate
from .index import build
from .sim import GraphFirstClient, GrepFirstClient

BASE = Shape()
FACTORS = {"modules": (4, 8, 16), "alias_rate": (0.0, 0.3, 0.7), "depth": (1, 2, 3), "untyped_share": (0.0, 0.3, 0.7)}
SEEDS = (1, 2, 3)
# setup: (client, mode, hints, follow hints)
SEEDED_SETUPS = {"files": ("grep", "files", False, False), "graph": ("graph", "graph", False, False),
                 "graph_unused": ("grep", "graph", False, False), "both": ("grep", "graph", True, True),
                 "both_selective": ("grep", "graph", "selective", True)}


def grid():
    """(factor, value, shape) for every point of the one factor at a time design."""
    for factor, values in FACTORS.items():
        for v in values:
            yield factor, v, replace(BASE, **{factor: v})


def run_one(repo: SeededRepo, kind: str, setup: str, graph=None) -> dict:
    client_kind, mode, hints, follow = SEEDED_SETUPS[setup]
    sc = repo.scenarios[kind]
    client = (GraphFirstClient(sc.question, files=repo.files) if client_kind == "graph"
              else GrepFirstClient(sc.question, files=repo.files, follow_hints=follow))
    r = run_scenario(client, sc, mode=mode, hints=hints, files=repo.files,
                     graph=graph if graph is not None else build(repo.files))
    return {"kind": kind, "template": repo.templates[kind], "setup": setup, "took": client.path_taken,
            "passed": r.passed, "label": r.rubric["label"], "calls": r.calls, "graph_calls": r.graph_calls,
            "context_tokens": r.context_tokens, "unused_tokens": r.rubric["unused_tokens"],
            "hinted": r.hinted, "missing": r.verdict["missing"], "extra": r.verdict["extra"]}


def run_grid(seeds=SEEDS, setups=tuple(SEEDED_SETUPS)) -> list[dict]:
    rows, cache = [], {}
    for factor, value, shape in grid():
        for seed in seeds:
            key = (seed, shape)
            if key not in cache:
                repo = generate(seed, shape)
                cache[key] = (repo, build(repo.files))
            repo, graph = cache[key]
            facts = repo.facts()
            for kind in KINDS:
                for setup in setups:
                    rows.append({"factor": factor, "value": value, **facts, **run_one(repo, kind, setup, graph)})
    return rows


def summary(rows: list[dict], by: tuple[str, ...]) -> dict:
    """Pass count, runs and mean context tokens per group and setup."""
    out: dict = {}
    for r in rows:
        k = tuple(r[b] for b in by) + (r["setup"],)
        s = out.setdefault(k, {"passed": 0, "runs": 0, "context": 0})
        s["passed"] += r["passed"]
        s["runs"] += 1
        s["context"] += r["context_tokens"]
    for s in out.values():
        s["mean_context"] = round(s["context"] / s["runs"])
    return out


def table_lines(rows: list[dict], setups=tuple(SEEDED_SETUPS)) -> list[str]:
    """One line per factor value: passed/runs and mean context tokens for each setup."""
    s = summary(rows, ("factor", "value"))
    lines = [f"{'factor':<14} {'value':>5}  " + "  ".join(f"{x:>16}" for x in setups)]
    for factor, values in FACTORS.items():
        for v in values:
            cells = [f"{s[factor, v, x]['passed']:>2}/{s[factor, v, x]['runs']} {s[factor, v, x]['mean_context']:>7}"
                     for x in setups if (factor, v, x) in s]
            lines.append(f"{factor:<14} {v:>5}  " + "  ".join(f"{c:>16}" for c in cells))
    k = summary(rows, ("kind",))
    for kind in KINDS:
        cells = [f"{k[kind, x]['passed']:>2}/{k[kind, x]['runs']} {k[kind, x]['mean_context']:>7}" for x in setups]
        lines.append(f"{'kind':<14} {kind:>5}  " + "  ".join(f"{c:>16}" for c in cells))
    t = summary([r for r in rows if r["kind"] == "impact" and r["depth"] > 1], ("template",))
    for i in sorted({k[0] for k in t}):
        cells = [f"{t[i, x]['passed']:>2}/{t[i, x]['runs']} {t[i, x]['mean_context']:>7}" for x in setups if (i, x) in t]
        lines.append(f"{'impact wording':<14} {i:>5}  " + "  ".join(f"{c:>16}" for c in cells))
    return lines


def write_rows(rows: list[dict], path: str) -> None:
    from pathlib import Path
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        for r in rows:
            fh.write(json.dumps(r, sort_keys=True) + "\n")
