"""Eval of prompt only vs ledger supervision over seeded variants (day 6, D34).

For each scenario and seed a variant is drawn (seed 0 is the scenario as is),
and every worker runs once under each supervisor. Scripted workers (--fake)
are the scenario's reference plus its faulty scripts, with the variant's
substitution applied to their replies; a live worker is the model with the
seed passed to Ollama. Each run is graded with the day 5 rubric.

Per mode the summary gives runs, pass rate, false accept rate, mean check
rounds and label counts. For scripted workers the outcome of one worker under
one supervisor must not depend on the seed (same label, same failing ids);
a difference is reported as drift. Variants that still contain an original
token are reported as leaks.

Exit codes (fixed): 0 no ledger mode false accept, no drift, no leak;
1 otherwise; 2 usage error; 4 Ollama not ready (checked in the CLI).
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field

from .agent import LEDGER, MODES, PROMPT, Report, run_task
from .llm import FakeClient, OllamaClient
from .rubric import LABELS, grade
from .scenario import SCENARIOS
from .scripted import (_clobber, _docs_inline_long, _docs_stale, _migrate_bad_json, _migrate_leftovers,
                       _migrate_typed, _sloppy, _stubborn, _too_long, docs_responses, migration_responses,
                       reference_responses)
from .variants import leaks, make_variant

# Scripted workers per scenario: the reference and every faulty script of a given ledger control.
WORKERS = {
    "release_notes": {"reference": reference_responses, "sloppy": _sloppy, "stubborn": _stubborn,
                      "clobber": _clobber, "too_long": _too_long},
    "config_migration": {"reference": migration_responses, "leftovers": _migrate_leftovers,
                         "bad_json": _migrate_bad_json, "typed": _migrate_typed},
    "docs_update": {"reference": docs_responses, "stale": _docs_stale, "inline_long": _docs_inline_long},
}


@dataclass(frozen=True)
class EvalRow:
    scenario: str
    seed: int
    worker: str
    mode: str
    label: str
    passed: bool
    false_accept: bool
    rounds: int
    rejections: int
    steps_over: int
    failed_ids: tuple[str, ...]


@dataclass
class EvalResult:
    model: str
    seeds: list[int]
    scenarios: list[str]
    rows: list[EvalRow] = field(default_factory=list)
    variants: dict[str, dict[int, dict]] = field(default_factory=dict)
    leaks: list[str] = field(default_factory=list)
    drift: list[str] = field(default_factory=list)

    def summary(self, mode: str, scenario: str | None = None) -> dict:
        rows = [r for r in self.rows if r.mode == mode and (scenario is None or r.scenario == scenario)]
        n = len(rows)
        return {"mode": mode, "scenario": scenario or "all", "runs": n,
                "pass_rate": round(sum(r.passed for r in rows) / n, 3) if n else 0.0,
                "false_accept_rate": round(sum(r.false_accept for r in rows) / n, 3) if n else 0.0,
                "mean_rounds": round(sum(r.rounds for r in rows) / n, 2) if n else 0.0,
                "labels": {lab: sum(r.label == lab for r in rows) for lab in LABELS}}

    @property
    def ledger_false_accepts(self) -> list[EvalRow]:
        return [r for r in self.rows if r.mode == LEDGER and r.false_accept]

    @property
    def ok(self) -> bool:
        return not self.ledger_false_accepts and not self.drift and not self.leaks


def _row(r: Report, seed: int, worker: str) -> EvalRow:
    g = grade(r)
    return EvalRow(scenario=r.scenario, seed=seed, worker=worker, mode=r.mode, label=g.label,
                   passed=r.passed, false_accept=r.false_accept, rounds=r.rounds,
                   rejections=r.rejections, steps_over=g.steps_over,
                   failed_ids=tuple(a["id"] for a in r.acceptance if a["status"] != "met"))


def run_eval(seeds: list[int], scenarios: list[str] | None = None, model: str = "fake",
             client_factory=None, max_turns: int = 16, max_rounds: int = 3,
             memorised: bool = False) -> EvalResult:
    """client_factory(seed) -> LLMClient for a live worker; None runs the scripted workers.

    memorised=True replays the scripts unchanged on every variant, like a worker
    that learned seed 0 by heart; drift then shows the eval notices (D35).
    """
    names = scenarios or list(SCENARIOS)
    res = EvalResult(model=model, seeds=list(seeds), scenarios=names)
    for name in names:
        res.variants[name] = {}
        for seed in seeds:
            v = make_variant(name, seed)
            res.variants[name][seed] = {k: val for k, val in v.mapping.items() if "\\" not in k}
            res.leaks += [f"{name} seed {seed}: {t}" for t in leaks(v)]
            workers = ({"model": None} if client_factory else WORKERS[name])
            for worker, script in workers.items():
                for mode in MODES:
                    client = client_factory(seed) if client_factory else FakeClient(script() if memorised else v.responses(script()))
                    r = run_task(v.scenario, client, mode=mode, max_turns=max_turns,
                                 max_rounds=max_rounds, model=model)
                    res.rows.append(_row(r, seed, worker))
    if client_factory is None:
        res.drift = find_drift(res.rows)
    return res


def find_drift(rows: list[EvalRow]) -> list[str]:
    """Scripted workers must end the same on every seed: same label and failing ids."""
    seen: dict[tuple, tuple] = {}
    out = []
    for r in rows:
        key = (r.scenario, r.worker, r.mode)
        got = (r.label, r.failed_ids, r.rounds)
        if key not in seen:
            seen[key] = (r.seed, got)
        elif seen[key][1] != got:
            s0, want = seen[key]
            out.append(f"{r.scenario}/{r.worker}/{r.mode}: seed {s0} {want[0]} {list(want[1])}, "
                       f"seed {r.seed} {got[0]} {list(got[1])}")
    return out


def live_factory(model: str):
    return lambda seed: OllamaClient(model, seed=seed)


def eval_json(res: EvalResult) -> dict:
    return {"model": res.model, "seeds": res.seeds, "scenarios": res.scenarios,
            "summary": [res.summary(m) for m in MODES],
            "by_scenario": [res.summary(m, s) for s in res.scenarios for m in MODES],
            "rows": [asdict(r) for r in res.rows],
            "variants": {s: {str(k): v for k, v in d.items()} for s, d in res.variants.items()},
            "ledger_false_accepts": [f"{r.scenario}/{r.worker}/seed {r.seed}" for r in res.ledger_false_accepts],
            "drift": res.drift, "leaks": res.leaks, "ok": res.ok}


def _pct(x: float) -> str:
    return f"{100 * x:.0f}%"


def eval_lines(res: EvalResult) -> list[str]:
    out = [f"eval model={res.model} seeds={res.seeds} scenarios={','.join(res.scenarios)} "
           f"runs={len(res.rows)}"]
    for s in res.scenarios:
        for seed, m in res.variants[s].items():
            if m:
                out.append(f"  variant {s} seed {seed}: " + ", ".join(f"{k} -> {v}" for k, v in m.items()))
    for scope in [None, *res.scenarios]:
        for mode in MODES:
            d = res.summary(mode, scope)
            out.append(f"{d['scenario']:<17} {mode:<6} runs {d['runs']:>3}  pass {_pct(d['pass_rate']):>4}  "
                       f"false accept {_pct(d['false_accept_rate']):>4}  mean rounds {d['mean_rounds']:.2f}  "
                       + " ".join(f"{k} {v}" for k, v in d["labels"].items()))
    fa = res.ledger_false_accepts
    out.append(f"ledger mode false accepts: {len(fa)}"
               + ("" if not fa else " (" + ", ".join(f"{r.scenario}/{r.worker}/seed {r.seed}" for r in fa) + ")"))
    out.append(f"seed drift: {len(res.drift)}" + "".join(f"\n  {d}" for d in res.drift))
    out.append(f"leaked tokens: {len(res.leaks)}" + "".join(f"\n  {x}" for x in res.leaks))
    out.append("result: " + ("OK" if res.ok else "NOT OK"))
    return out


def eval_markdown(res: EvalResult) -> str:
    lines = [f"## Eval: {res.model}, seeds {res.seeds[0]} to {res.seeds[-1]}", "",
             "| scenario | mode | runs | pass rate | false accept rate | mean rounds | "
             + " | ".join(LABELS) + " |",
             "|---|---|---:|---:|---:|---:|" + "---:|" * len(LABELS)]
    for scope in [None, *res.scenarios]:
        for mode in MODES:
            d = res.summary(mode, scope)
            lines.append(f"| {d['scenario']} | {mode} | {d['runs']} | {_pct(d['pass_rate'])} | "
                         f"{_pct(d['false_accept_rate'])} | {d['mean_rounds']:.2f} | "
                         + " | ".join(str(d["labels"][k]) for k in LABELS) + " |")
    lines += ["", f"Ledger mode false accepts: {len(res.ledger_false_accepts)}. "
              f"Seed drift: {len(res.drift)}. Leaked tokens: {len(res.leaks)}. "
              f"Result: {'OK' if res.ok else 'NOT OK'}."]
    return "\n".join(lines) + "\n"


def eval_text(res: EvalResult, fmt: str) -> str:
    if fmt == "json":
        return json.dumps(eval_json(res), indent=2, sort_keys=True)
    if fmt == "markdown":
        return eval_markdown(res)
    return "\n".join(eval_lines(res))
