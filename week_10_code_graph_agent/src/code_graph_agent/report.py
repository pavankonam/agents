"""Rebuild the seeded results from recorded rows, and check them against a rerun (day 7, D28 to D30).

`seeded --out` writes one JSON row per (factor, value, seed, question kind, setup). `report`
reads any number of those files and rebuilds the tables without running anything. A row seen
twice (same key) keeps the last line.

The headline counts each distinct repository once. The grid varies one factor at a time around
a base shape, so the base appears under all four factors; day 6's totals by kind counted it four
times (D26). Here a run is keyed by seed, shape, kind and setup, which leaves 27 repositories and
81 questions per setup.

`--check` regenerates the repository of every row from its seed and shape. The shape must be the
one its factor and value name around the base, the generator's counts (files, lines, aliases,
untyped callers) and the question wording must match what was recorded, and the run is done again
and compared field by field. A missing point of the grid is reported too, so a file cut short
cannot pass as complete.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field, replace

from .gen import KINDS, Shape, generate
from .index import build
from .rubric import LABELS
from .seeded import BASE, FACTORS, SEEDED_SETUPS, SEEDS, grid, run_one

SHAPE_KEYS = ("modules", "alias_rate", "depth", "untyped_share")
FACT_KEYS = ("seed", *SHAPE_KEYS, "files", "lines", "aliased_direct", "aliased_all", "untyped")
RUN_KEYS = ("kind", "template", "setup", "took", "passed", "label", "calls", "graph_calls", "context_tokens",
            "unused_tokens", "hinted", "missing", "extra")
KEYS = ("factor", "value", *FACT_KEYS, *RUN_KEYS)
SETUPS = tuple(SEEDED_SETUPS)


class ReportError(ValueError):
    pass


@dataclass
class Loaded:
    rows: list[dict] = field(default_factory=list)
    lines: int = 0
    replaced: int = 0


def key(r: dict) -> tuple:
    return (r["factor"], r["value"], r["seed"], r["kind"], r["setup"])


def _valid(r) -> dict:
    if not isinstance(r, dict):
        raise ReportError("not a JSON object")
    missing = [k for k in KEYS if k not in r]
    if missing:
        raise ReportError("seeded row missing " + ", ".join(missing))
    if r["factor"] not in FACTORS:
        raise ReportError(f"unknown factor {r['factor']!r}")
    if r["setup"] not in SEEDED_SETUPS:
        raise ReportError(f"unknown setup {r['setup']!r}")
    if r["kind"] not in KINDS:
        raise ReportError(f"unknown question kind {r['kind']!r}")
    if r["label"] not in LABELS:
        raise ReportError(f"unknown label {r['label']!r}")
    if (r["label"] == "WRONG") == bool(r["passed"]):
        raise ReportError(f"label {r['label']} does not fit passed {r['passed']!r}")
    if not isinstance(r["seed"], int) or isinstance(r["seed"], bool) or r["seed"] < 0:
        raise ReportError(f"bad seed {r['seed']!r}")
    return r


def load(paths: list[str]) -> Loaded:
    """Read every file in order; the same key twice keeps the last line."""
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
            k = key(r)
            out.replaced += k in keep
            keep.pop(k, None)
            keep[k] = r
    out.rows = list(keep.values())
    return out


def shape_of(r: dict) -> Shape:
    return Shape(**{k: r[k] for k in SHAPE_KEYS})


def check(loaded: Loaded) -> tuple[int, list[str]]:
    """Return (rows rerun, differences)."""
    diffs, cache = [], {}
    for r in loaded.rows:
        where = f"{r['factor']}={r['value']} seed {r['seed']} {r['kind']} {r['setup']}"
        try:
            named = replace(BASE, **{r["factor"]: r["value"]})
        except (TypeError, ValueError) as exc:
            diffs.append(f"{where}: factor and value give no shape ({exc})")
            continue
        if shape_of(r) != named:
            diffs.append(f"{where}: shape recorded {shape_of(r)}, its factor and value name {named}")
            continue
        ck = (r["seed"], named)
        if ck not in cache:
            repo = generate(r["seed"], named)
            cache[ck] = (repo, build(repo.files))
        repo, graph = cache[ck]
        facts = repo.facts()
        diffs += [f"{where}: {k} recorded {r[k]!r}, the generator now gives {facts[k]!r}"
                  for k in FACT_KEYS if r[k] != facts[k]]
        if r["template"] != repo.templates[r["kind"]]:
            diffs.append(f"{where}: wording recorded {r['template']}, the seed now gives {repo.templates[r['kind']]}")
        fresh = run_one(repo, r["kind"], r["setup"], graph)
        diffs += [f"{where}: {k} recorded {r[k]!r}, rerun {fresh[k]!r}" for k in RUN_KEYS if r[k] != fresh[k]]
    want = {(f, v, s, k, x) for f, v, _ in grid() for s in SEEDS for k in KINDS for x in SETUPS}
    have = {key(r) for r in loaded.rows}
    if want - have:
        diffs.append(f"{len(want - have)} of {len(want)} grid runs have no row")
    return len(loaded.rows), diffs


def distinct(rows: list[dict]) -> list[dict]:
    """One row per (seed, shape, kind, setup): the base shape counted once, not once per factor."""
    seen, out = set(), []
    for r in rows:
        k = (r["seed"], shape_of(r), r["kind"], r["setup"])
        if k not in seen:
            seen.add(k)
            out.append(r)
    return out


def headline(rows: list[dict]) -> dict:
    out = {}
    for x in SETUPS:
        rs = [r for r in rows if r["setup"] == x]
        if not rs:
            continue
        n = len(rs)
        out[x] = {"runs": n, "passed": sum(r["passed"] for r in rs),
                  "labels": {lb: sum(r["label"] == lb for r in rs) for lb in LABELS},
                  "calls": round(sum(r["calls"] for r in rs) / n, 2),
                  "graph_calls": sum(r["graph_calls"] for r in rs),
                  "context": round(sum(r["context_tokens"] for r in rs) / n),
                  "unused": round(sum(r["unused_tokens"] for r in rs) / n)}
    return out


def paired(rows: list[dict], a: str, b: str) -> dict:
    """Mean context tokens of a and b on the questions both answer right."""
    idx = {(r["seed"], shape_of(r), r["kind"], r["setup"]): r for r in rows}
    both = [(idx[k], idx[k[:3] + (b,)]) for k in idx if k[3] == a and k[:3] + (b,) in idx
            and idx[k]["passed"] and idx[k[:3] + (b,)]["passed"]]
    if not both:
        return {"questions": 0}
    n = len(both)
    return {"questions": n, a: round(sum(x["context_tokens"] for x, _ in both) / n),
            b: round(sum(y["context_tokens"] for _, y in both) / n),
            "cheaper": sum(x["context_tokens"] < y["context_tokens"] for x, y in both)}


def _group(rows, by) -> dict:
    out: dict = {}
    for r in rows:
        s = out.setdefault(tuple(r[b] for b in by) + (r["setup"],), {"passed": 0, "runs": 0, "context": 0})
        s["passed"] += r["passed"]
        s["runs"] += 1
        s["context"] += r["context_tokens"]
    return out


def _cells(g, prefix) -> list[str]:
    return [f"{g[prefix + (x,)]['passed']}/{g[prefix + (x,)]['runs']}, {round(g[prefix + (x,)]['context'] / g[prefix + (x,)]['runs'])}"
            if prefix + (x,) in g else "-" for x in SETUPS]


def report_markdown(loaded: Loaded, checked: tuple[int, list[str]] | None = None) -> str:
    rows = loaded.rows
    d = distinct(rows)
    repos = len({(r["seed"], shape_of(r)) for r in d})
    head = "| | " + " | ".join(SETUPS) + " |"
    rule = "| --- |" + " --- |" * len(SETUPS)
    out = ["# Week 10 results", "",
           "Rebuilt by `report` from rows written by `seeded --out` (D28). Each repository comes from a seed and a",
           "shape; its answers come from the generator's plan. The agents are habits written as code (D20, D24),",
           "so the numbers repeat exactly; a model picks its own tools and words.", "",
           f"## Headline: {repos} distinct repositories, each question once", "",
           "| Setup | Right | WRONG | ERRORS | WASTEFUL | CLEAN | Mean calls | Graph calls | Mean context tokens | Mean unused tokens |",
           "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"]
    for x, h in headline(d).items():
        lb = h["labels"]
        out.append(f"| {x} | {h['passed']} of {h['runs']} | {lb['WRONG']} | {lb['ERRORS']} | {lb['WASTEFUL']} | "
                   f"{lb['CLEAN']} | {h['calls']} | {h['graph_calls']} | {h['context']} | {h['unused']} |")
    p = paired(d, "graph", "files")
    if p["questions"]:
        out += ["", f"On the {p['questions']} questions that `graph` and `files` both answer right, `graph` uses "
                f"{p['graph']} mean context tokens against {p['files']}, and is cheaper on {p['cheaper']} of them."]
    k = _group(d, ("kind",))
    out += ["", "## By question kind (distinct repositories; passed/runs, mean context tokens)", "", head, rule]
    out += [f"| {kind} | " + " | ".join(_cells(k, (kind,))) + " |" for kind in KINDS if any((kind, x) in k for x in SETUPS)]
    f = _group(rows, ("factor", "value"))
    out += ["", "## By factor, one at a time around the base shape", "",
            f"Base: {BASE.modules} modules, alias rate {BASE.alias_rate}, depth {BASE.depth}, untyped share "
            f"{BASE.untyped_share}. Each cell is 3 seeds by 3 questions.", "", "| factor = value | " + head[4:], rule]
    out += [f"| {fa} = {v} | " + " | ".join(_cells(f, (fa, v))) + " |"
            for fa, vals in FACTORS.items() for v in vals if any((fa, v, x) in f for x in SETUPS)]
    w = _group([r for r in d if r["kind"] == "impact" and r["depth"] > 1], ("template",))
    out += ["", "## Impact questions at depth 2 or more, by wording", "",
            "Wording 0 contains the cue \"through other functions\"; 1 and 2 do not (D24).", "", "| wording | " + head[4:], rule]
    out += [f"| {t} | " + " | ".join(_cells(w, (t,))) + " |" for t in sorted({k[0] for k in w})]
    if checked is not None:
        n, diffs = checked
        out += ["", f"Check: {n} rows rerun from their seeds, shapes and wordings, {len(diffs)} differences."]
    return "\n".join(out).rstrip() + "\n"


def report_lines(loaded: Loaded) -> list[str]:
    d = distinct(loaded.rows)
    out = [f"{loaded.lines} lines, {len(loaded.rows)} rows kept, {loaded.replaced} replaced by a later line, "
           f"{len(d)} distinct runs"]
    for x, h in headline(d).items():
        out.append(f"{x:<15} {h['passed']:>3}/{h['runs']}  calls {h['calls']:>5}  context {h['context']:>5}  "
                   f"unused {h['unused']:>4}  " + " ".join(f"{lb} {n}" for lb, n in h["labels"].items()))
    return out


def report_json(loaded: Loaded) -> dict:
    d = distinct(loaded.rows)
    return {"lines": loaded.lines, "replaced": loaded.replaced, "distinct_runs": len(d),
            "headline": headline(d), "graph_vs_files": paired(d, "graph", "files")}
