"""Rebuild the results from recorded runs (D33 to D35).

`eval --record` appends one JSON row per (seed, stack). `report` reads any number of those
files and rebuilds the tables without running anything: a headline per agent and stack, the
costs on seeds both stacks pass, and the breakdowns by cap, size and scenario, the same numbers
`eval` prints.

Rows are keyed by agent, seed and stack, so recording a seed twice keeps the last line, and rows
of the simulated agent and of a model never mix.

`--check` does two things. Every row, also one of a model, must name the scenario, size and cap
that its seed gives under the current code; otherwise the code that made the variants has
changed and the row describes a different task. Rows of the simulated agent are also run again
and compared field by field. Rows of a model are not rerun: they need Ollama, and a model is not
repeatable bit for bit across versions."""

from __future__ import annotations

import json
from dataclasses import dataclass, field

from .evals import STACKS, breakdown, row, run_variant, summary, variant
from .rubric import LABELS

KEYS = ("agent", "seed", "scenario", "size", "cap", "stack", "passed", "label", "searches", "loaded",
        "first_search", "lost", "schema_tokens", "search_tokens", "unused_tokens")
SIMULATED = "simulated"


class ReportError(ValueError):
    pass


@dataclass
class Loaded:
    rows: list[dict] = field(default_factory=list)
    lines: int = 0
    replaced: int = 0


def _valid(r) -> dict:
    if not isinstance(r, dict):
        raise ReportError("not a JSON object")
    missing = [k for k in KEYS if k not in r]
    if missing:
        raise ReportError("eval row missing " + ", ".join(missing))
    if r["stack"] not in STACKS:
        raise ReportError(f"unknown stack {r['stack']!r}")
    if r["label"] not in LABELS:
        raise ReportError(f"unknown label {r['label']!r}")
    if r["lost"] not in ("", "cap", "other") or bool(r["lost"]) == bool(r["passed"]):
        raise ReportError(f"lost {r['lost']!r} does not fit passed {r['passed']!r}")
    if not isinstance(r["seed"], int) or r["seed"] < 0:
        raise ReportError(f"bad seed {r['seed']!r}")
    return r


def load(paths: list[str]) -> Loaded:
    """Read every file in order. The same (agent, seed, stack) twice keeps the last line."""
    keep: dict[tuple, dict] = {}
    out = Loaded()
    for path in paths:
        try:
            with open(path, encoding="utf-8") as fh:
                text = fh.read()
        except OSError as exc:
            raise ReportError(f"cannot read {path}: {exc}") from exc
        for no, line in enumerate(text.splitlines(), 1):
            if not line.strip():
                continue
            try:
                r = _valid(json.loads(line))
            except ValueError as exc:
                raise ReportError(f"{path}:{no}: {exc}") from exc
            out.lines += 1
            key = (r["agent"], r["seed"], r["stack"])
            out.replaced += key in keep
            keep.pop(key, None)
            keep[key] = r
    out.rows = list(keep.values())
    return out


def by_agent(rows: list[dict]) -> dict[str, list[dict]]:
    """The simulated agent first, then models by name; rows by seed, then stack order."""
    groups: dict[str, list[dict]] = {}
    order = list(STACKS)
    for r in sorted(rows, key=lambda r: (r["seed"], order.index(r["stack"]))):
        groups.setdefault(r["agent"], []).append(r)
    return dict(sorted(groups.items(), key=lambda kv: (kv[0] != SIMULATED, kv[0])))


def check(loaded: Loaded) -> tuple[int, list[str]]:
    """Return (simulated rows rerun, differences)."""
    diffs, n = [], 0
    for r in loaded.rows:
        v = variant(r["seed"])
        where = f"{r['agent']} seed {r['seed']} {r['stack']}"
        for k in ("scenario", "size", "cap"):
            if r[k] != getattr(v, k):
                diffs.append(f"{where}: {k} recorded {r[k]!r}, the seed now gives {getattr(v, k)!r}")
        if r["agent"] != SIMULATED:
            continue
        n += 1
        fresh = row(v, r["stack"], run_variant(v, r["stack"]))
        diffs += [f"{where}: {k} recorded {r[k]!r}, rerun {fresh[k]!r}" for k in KEYS if r[k] != fresh[k]]
    return n, diffs


def _cost(c: dict) -> str:
    return f"{c['searches']:.2f} | {c['schema_tokens']:.0f} | {c['unused_tokens']:.0f} | {c['search_tokens']:.0f}"


def agent_markdown(agent: str, rows: list[dict]) -> list[str]:
    s = summary(rows)
    out = [f"## {agent}", "",
           "| Stack | Runs | Passed | Lost to the cap | Lost otherwise | Write never confirmed | Goal tool from the first search |",
           "| --- | ---: | ---: | ---: | ---: | ---: | ---: |"]
    out += [f"| {k} | {x['runs']} | {x['passed']} | {x['cap']} | {x['other']} | {x['unconfirmed']} | {x['first_search']} |"
            for k, x in s.items()]
    pairs = [(k, x) for k, x in s.items() if k != "closure" and x["shared"]]
    if pairs:
        out += ["", "Means per run on the seeds that closure and the other stack both pass:", "",
                "| Pair | Seeds | Searches | Schema tokens | On tools never called | Search result tokens |",
                "| --- | ---: | --- | --- | --- | --- |"]
        for k, x in pairs:
            a, b = (_cost(x[c]).split(" | ") for c in ("closure_cost", "cost"))
            out.append(f"| closure / {k} | {x['shared']} | " + " | ".join(f"{p} / {q}" for p, q in zip(a, b)) + " |")
    for key in ("cap", "size", "scenario"):
        cells = breakdown(rows, key)
        stacks = [k for k in STACKS if any(k in c for c in cells.values())]
        out += ["", f"| {key} | " + " | ".join(stacks) + " |", "| --- |" + " ---: |" * len(stacks)]
        out += [f"| {value} | " + " | ".join("{} of {}".format(*c[k]) if k in c else "-" for k in stacks) + " |"
                for value, c in cells.items()]
    return out + [""]


def report_markdown(loaded: Loaded, checked: tuple[int, list[str]] | None = None) -> str:
    groups = by_agent(loaded.rows)
    out = ["# Week 09 results", "",
           "Rebuilt by `report` from recorded `eval --record` rows (D33). Each seed fixes the scenario, the order of the",
           "search wordings, the catalog size and the cap on loaded tools. `simulated` is the agent of D29 to D32,",
           "which knows the tools its task takes; a model picks its own search words.", ""]
    if set(groups) <= {SIMULATED}:
        out += ["No model rows are recorded yet: the automation's shell has no Ollama. Run "
                "`bash results/run_live.sh` on a machine with Ollama to add them.", ""]
    for agent, rows in groups.items():
        out += agent_markdown(agent, rows)
    if checked is not None:
        n, diffs = checked
        out.append(f"Check: {n} simulated rows rerun, every row's variant compared with its seed, "
                   f"{len(diffs)} differences.")
    return "\n".join(out).rstrip() + "\n"


def report_lines(loaded: Loaded) -> list[str]:
    from .evals import summary_lines
    out = [f"{loaded.lines} lines, {len(loaded.rows)} rows kept, {loaded.replaced} replaced by a later line"]
    for agent, rows in by_agent(loaded.rows).items():
        out += [f"== {agent}", *summary_lines(rows)]
    return out


def report_json(loaded: Loaded) -> dict:
    return {"lines": loaded.lines, "replaced": loaded.replaced,
            "agents": {a: summary(rs) for a, rs in by_agent(loaded.rows).items()}}
