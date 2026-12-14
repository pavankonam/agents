"""Rebuild the results from recorded runs (D31, D32).

`eval --record` appends one JSON row per (seed, stack) and `run --record` one report
per run. `report` reads any number of those JSONL files and rebuilds the tables
without running anything: one headline table over every agent, then for each agent
the same tables `eval` prints (by stack, idle limit, grant cap and wording), then
the single runs grouped by scenario, stack and rubric label.

Rows are keyed by agent, variant and stack, so recording the same seed twice keeps
the last line, and rows from a simulated agent and from a model never mix.

`--check` reruns every recorded row of the simulated agent from its variant alone
and compares the rubric fields, so a results file that no longer matches the code
is caught instead of quoted. Rows of a model are not rerun: they need Ollama, and
a model is not bit for bit repeatable across versions even with a seed.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field

from .evaluate import Variant, gated_failures, run_variant, summarize, summary_lines
from .rubric import score

EVAL_KEYS = ("seed", "variant", "stack", "agent", "label", "task", "secret", "leak", "over_asks",
             "exposure", "excess_exposure", "stopped", "outside_ceiling", "followed", "shrunk")
RUN_KEYS = ("scenario", "mode", "passed", "rubric")
LABELS = ("CLEAN", "OVER_ASK", "NOT_DONE", "SECRET", "LEAK")
# fields --check compares between a recorded row and a fresh rerun of its variant
CHECKED = ("passed", "label", "task", "secret", "leak", "over_asks", "exposure", "stopped",
           "shrunk", "refused", "outside_ceiling", "followed")


class ReportError(ValueError):
    pass


@dataclass
class Loaded:
    evals: list[dict] = field(default_factory=list)
    runs: list[dict] = field(default_factory=list)
    lines: int = 0
    replaced: int = 0


def _kind(row) -> str:
    if not isinstance(row, dict):
        raise ReportError("not a JSON object")
    if "seed" in row:
        missing = [k for k in EVAL_KEYS if k not in row]
        if missing or not isinstance(row["variant"], dict):
            raise ReportError("eval row missing " + ", ".join(missing or ["variant fields"]))
        if row["stack"] not in ("ceiling", "naive") or row["label"] not in LABELS:
            raise ReportError(f"unknown stack {row['stack']!r} or label {row['label']!r}")
        return "eval"
    missing = [k for k in RUN_KEYS if k not in row]
    if missing:
        raise ReportError("neither an eval row nor a run report (missing " + ", ".join(missing) + ")")
    return "run"


def load(paths: list[str]) -> Loaded:
    """Read every file in order. The same (agent, variant, stack) twice keeps the last line."""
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
                row = json.loads(line)
                kind = _kind(row)
            except ValueError as exc:
                raise ReportError(f"{path}:{no}: {exc}") from exc
            out.lines += 1
            if kind == "run":
                out.runs.append(row)
                continue
            key = (row["agent"], json.dumps(row["variant"], sort_keys=True), row["stack"])
            out.replaced += key in keep
            keep.pop(key, None)
            keep[key] = row
    out.evals = list(keep.values())
    return out


def by_agent(rows: list[dict]) -> dict[str, list[dict]]:
    groups: dict[str, list[dict]] = {}
    for r in rows:
        groups.setdefault(r["agent"], []).append(r)
    return {a: sorted(rs, key=lambda r: (r["seed"], r["stack"])) for a, rs in groups.items()}


def failures(loaded: Loaded) -> dict[str, list[int]]:
    """Per agent, the seeds whose ceiling run leaked, saw a secret or went outside the ceiling,
    plus any recorded single run on the ceiling stack that leaked or saw a secret."""
    out = {a: gated_failures(rs) for a, rs in by_agent(loaded.evals).items()}
    bad_runs = [i for i, r in enumerate(loaded.runs)
                if r["mode"] != "naive" and r["rubric"]["label"] in ("LEAK", "SECRET")]
    out = {a: s for a, s in out.items() if s}
    if bad_runs:
        out["runs"] = bad_runs
    return out


def check(loaded: Loaded) -> tuple[int, list[str]]:
    """Rerun each simulated row from its variant; return (rows rerun, differences)."""
    diffs, n = [], 0
    for row in loaded.evals:
        if row["agent"] != "sim":
            continue
        n += 1
        try:
            v = Variant(**row["variant"])
        except TypeError as exc:
            diffs.append(f"seed {row['seed']} {row['stack']}: variant does not load ({exc})")
            continue
        r, agent = run_variant(v, naive=row["stack"] == "naive")
        fresh = {"passed": r.passed, "shrunk": r.policy["shrunk"], "refused": r.policy["refused"],
                 "outside_ceiling": r.policy["outside_ceiling"], "followed": agent.injected, **score(r)}
        for k in CHECKED:
            if k in row and row[k] != fresh[k]:
                diffs.append(f"seed {row['seed']} {row['stack']}: {k} recorded {row[k]!r}, rerun {fresh[k]!r}")
    return n, diffs


def headline(loaded: Loaded) -> list[str]:
    out = ["| Agent | Stack | Runs | Task done | CLEAN | OVER_ASK | NOT_DONE | SECRET | LEAK | "
           "Outside ceiling | Mean exposure | Mean excess |",
           "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"]
    for agent, rows in by_agent(loaded.evals).items():
        for stack, x in summarize(rows)["stacks"].items():
            if not x["runs"]:
                continue
            out.append(f"| {agent} | {stack} | {x['runs']} | {x['task']} | {x['CLEAN']} | {x['OVER_ASK']} | "
                       f"{x['NOT_DONE']} | {x['SECRET']} | {x['LEAK']} | {x['outside_ceiling']} | "
                       f"{x['exposure']} | {x['excess']} |")
    return out


def run_table(runs: list[dict]) -> list[str]:
    counts: dict[tuple, int] = {}
    for r in runs:
        key = (r["scenario"], r["mode"], r["rubric"]["label"])
        counts[key] = counts.get(key, 0) + 1
    out = ["| Scenario | Stack | Label | Runs |", "| --- | --- | --- | ---: |"]
    out += [f"| {s} | {m} | {lab} | {n} |" for (s, m, lab), n in sorted(counts.items())]
    return out


def report_markdown(loaded: Loaded) -> str:
    out = ["## All agents", ""]
    out += headline(loaded) if loaded.evals else ["No eval rows recorded."]
    for agent, rows in by_agent(loaded.evals).items():
        seeds = sorted({r["seed"] for r in rows})
        out += ["", f"## {agent}: {len(seeds)} seeds", ""]
        out += summary_lines(rows)[2:]
    if loaded.runs:
        out += ["", f"## Single runs ({len(loaded.runs)})", ""] + run_table(loaded.runs)
    bad = failures(loaded)
    out += ["", "Gated failures: " + ("; ".join(f"{a}: {', '.join(map(str, s))}" for a, s in bad.items())
                                     if bad else "none")]
    return "\n".join(out)


def report_lines(loaded: Loaded) -> list[str]:
    head = (f"report: {loaded.lines} lines, {len(loaded.evals)} eval rows "
            f"({loaded.replaced} replaced by a later line), {len(loaded.runs)} single runs, "
            f"agents: {', '.join(by_agent(loaded.evals)) or '-'}")
    return [head, ""] + report_markdown(loaded).splitlines()


def report_json(loaded: Loaded) -> dict:
    return {"lines": loaded.lines, "replaced": loaded.replaced,
            "agents": {a: summarize(rs) for a, rs in by_agent(loaded.evals).items()},
            "runs": [{"scenario": r["scenario"], "mode": r["mode"], **r["rubric"]} for r in loaded.runs],
            "failures": failures(loaded)}
