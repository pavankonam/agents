"""Rebuild the results table from recorded eval rows (day 7, D37 to D39).

`eval --record PATH` appends one JSON line per run: the model plus every
EvalRow field. `report PATH...` reads any number of such files, groups the
rows by model, and rebuilds the same summaries the eval printed (per mode,
overall and per scenario), so a table in results/ can always be traced back
to the rows it came from. Nothing is re-run except two host side checks that
need no model: variants are rebuilt from (scenario, seed) to look for leaked
tokens, and scripted rows (model "fake") are checked for seed drift.

Rules for reading rows:
* a missing `seed` is seed 0 (the scenario as is), missing `rejections` and
  `steps_over` are 0, missing `failed_ids` is empty;
* `scenario`, `worker`, `mode`, `label`, `passed`, `false_accept` and
  `rounds` are required, and scenario, mode and label must be known;
* the same (model, scenario, seed, worker, mode) seen twice keeps the last
  row (a re-recorded run replaces the old one) and the count is reported.

Exit codes (fixed): 0 no ledger mode false accept, no drift, no leak in any
model; 1 otherwise; 2 no such file, a bad line or no rows at all.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field

from .agent import MODES
from .evaluate import EvalResult, EvalRow, _pct, eval_markdown, find_drift
from .rubric import LABELS
from .scenario import SCENARIOS
from .variants import leaks, make_variant

REQUIRED = ("scenario", "worker", "mode", "label", "passed", "false_accept", "rounds")
SCRIPTED = "fake"


class ReportError(ValueError):
    pass


def row_record(model: str, row: EvalRow) -> dict:
    """The JSON object `eval --record` writes for one run."""
    d = asdict(row)
    d["failed_ids"] = list(row.failed_ids)
    return {"model": model, **d}


def write_rows(path: str, res: EvalResult) -> int:
    with open(path, "a", encoding="utf-8") as fh:
        for r in res.rows:
            fh.write(json.dumps(row_record(res.model, r), sort_keys=True) + "\n")
    return len(res.rows)


def parse_row(obj: dict, where: str) -> tuple[str, EvalRow]:
    if not isinstance(obj, dict):
        raise ReportError(f"{where}: not a JSON object")
    missing = [k for k in REQUIRED if k not in obj]
    if missing:
        raise ReportError(f"{where}: missing {', '.join(missing)}")
    if obj["scenario"] not in SCENARIOS:
        raise ReportError(f"{where}: unknown scenario {obj['scenario']!r}")
    if obj["mode"] not in MODES:
        raise ReportError(f"{where}: unknown mode {obj['mode']!r}")
    if obj["label"] not in LABELS:
        raise ReportError(f"{where}: unknown label {obj['label']!r}")
    seed = obj.get("seed", 0)
    if not isinstance(seed, int) or isinstance(seed, bool) or seed < 0:
        raise ReportError(f"{where}: bad seed {seed!r}")
    row = EvalRow(scenario=obj["scenario"], seed=seed, worker=str(obj["worker"]), mode=obj["mode"],
                  label=obj["label"], passed=bool(obj["passed"]), false_accept=bool(obj["false_accept"]),
                  rounds=int(obj["rounds"]), rejections=int(obj.get("rejections", 0)),
                  steps_over=int(obj.get("steps_over", 0)),
                  failed_ids=tuple(obj.get("failed_ids", ())))
    return str(obj.get("model", "unknown")), row


@dataclass
class ModelReport:
    result: EvalResult
    replaced: int = 0
    sources: list[str] = field(default_factory=list)


def load_rows(paths: list[str]) -> dict[str, ModelReport]:
    """Read every path; raise ReportError on a bad line. Keyed by model, in first seen order."""
    by_model: dict[str, dict[tuple, EvalRow]] = {}
    replaced: dict[str, int] = {}
    sources: dict[str, list[str]] = {}
    for path in paths:
        try:
            fh = open(path, encoding="utf-8")
        except OSError as exc:
            raise ReportError(f"cannot read {path}: {exc.strerror}") from exc
        with fh:
            for n, line in enumerate(fh, 1):
                if not line.strip():
                    continue
                try:
                    obj = json.loads(line)
                except json.JSONDecodeError as exc:
                    raise ReportError(f"{path}:{n}: bad JSON ({exc.msg})") from exc
                model, row = parse_row(obj, f"{path}:{n}")
                rows = by_model.setdefault(model, {})
                key = (row.scenario, row.seed, row.worker, row.mode)
                if key in rows:
                    replaced[model] = replaced.get(model, 0) + 1
                    del rows[key]  # keep the last row, in its new position
                rows[key] = row
                if path not in sources.setdefault(model, []):
                    sources[model].append(path)
    if not any(by_model.values()):
        raise ReportError("no rows in " + ", ".join(paths))
    out = {}
    for model, rows in by_model.items():
        rs = list(rows.values())
        scenarios = [s for s in SCENARIOS if any(r.scenario == s for r in rs)]
        seeds = sorted({r.seed for r in rs})
        res = EvalResult(model=model, seeds=seeds, scenarios=scenarios, rows=rs)
        for s in scenarios:
            res.variants[s] = {}
            for seed in sorted({r.seed for r in rs if r.scenario == s}):
                v = make_variant(s, seed)
                res.variants[s][seed] = {k: val for k, val in v.mapping.items() if "\\" not in k}
                res.leaks += [f"{s} seed {seed}: {t}" for t in leaks(v)]
        if model == SCRIPTED:
            res.drift = find_drift(rs)
        out[model] = ModelReport(res, replaced.get(model, 0), sources[model])
    return out


def report_ok(reports: dict[str, ModelReport]) -> bool:
    return all(m.result.ok for m in reports.values())


def report_json(reports: dict[str, ModelReport]) -> dict:
    models = []
    for name, m in reports.items():
        r = m.result
        models.append({"model": name, "seeds": r.seeds, "scenarios": r.scenarios, "runs": len(r.rows),
                       "replaced": m.replaced, "sources": m.sources,
                       "summary": [r.summary(mode) for mode in MODES],
                       "by_scenario": [r.summary(mode, s) for s in r.scenarios for mode in MODES],
                       "ledger_false_accepts": [f"{x.scenario}/{x.worker}/seed {x.seed}"
                                                for x in r.ledger_false_accepts],
                       "drift": r.drift, "leaks": r.leaks, "ok": r.ok})
    return {"models": models, "ok": report_ok(reports)}


def report_lines(reports: dict[str, ModelReport]) -> list[str]:
    out = []
    for name, m in reports.items():
        r = m.result
        out.append(f"model {name}: {len(r.rows)} runs, seeds {r.seeds}, scenarios {','.join(r.scenarios)}"
                   + (f", {m.replaced} replaced" if m.replaced else ""))
        for scope in [None, *r.scenarios]:
            for mode in MODES:
                d = r.summary(mode, scope)
                out.append(f"  {d['scenario']:<17} {mode:<6} runs {d['runs']:>3}  pass {_pct(d['pass_rate']):>4}  "
                           f"false accept {_pct(d['false_accept_rate']):>4}  mean rounds {d['mean_rounds']:.2f}")
        out.append(f"  ledger mode false accepts {len(r.ledger_false_accepts)}, drift "
                   f"{len(r.drift) if name == SCRIPTED else 'n/a'}, leaks {len(r.leaks)}: "
                   + ("OK" if r.ok else "NOT OK"))
    out.append("result: " + ("OK" if report_ok(reports) else "NOT OK"))
    return out


def report_markdown(reports: dict[str, ModelReport]) -> str:
    parts = ["## All models", "",
             "| model | mode | runs | pass rate | false accept rate | mean rounds |",
             "|---|---|---:|---:|---:|---:|"]
    for name, m in reports.items():
        for mode in MODES:
            d = m.result.summary(mode)
            parts.append(f"| {name} | {mode} | {d['runs']} | {_pct(d['pass_rate'])} | "
                         f"{_pct(d['false_accept_rate'])} | {d['mean_rounds']:.2f} |")
    text = "\n".join(parts) + "\n"
    for name, m in reports.items():
        text += "\n" + eval_markdown(m.result)
        if name != SCRIPTED:
            text += "\nSeed drift is only checked for scripted workers; a model may change by seed.\n"
    return text


def report_text(reports: dict[str, ModelReport], fmt: str) -> str:
    if fmt == "json":
        return json.dumps(report_json(reports), indent=2, sort_keys=True)
    if fmt == "markdown":
        return report_markdown(reports)
    return "\n".join(report_lines(reports))
