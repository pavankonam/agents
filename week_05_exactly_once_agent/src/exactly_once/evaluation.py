"""Eval over seeded fault schedules: guard on vs off (D33 to D36).

For every scenario and seed, `fault_schedule` draws a fault plan from a
random generator seeded by the scenario name and the seed, so a seed means
the same faults on every machine. Seed 0 is always the clean plan (no
faults). Each plan runs twice on a fresh desk: with the guard (idempotency
keys, journal, probe) and without it (the naive baseline). The verdict of
every run still comes from the desk's effect list only (D10, D11).

The summary has one row per scenario and guard plus an ALL row per guard:
pass rate, runs with a duplicated effect, runs with a missing effect,
duplicated and missing effect counts, unknown outcomes, escalations and the
mean rubric score. The invariant the week is about is checked here too:
with the guard on, no seed may ever produce a duplicated effect.

Exit codes (same table as `run`): 0 the invariant holds and the guarded pass
rate is at least --min-pass-rate, 1 it does not, 2 usage, 4 Ollama not ready.
"""

from __future__ import annotations

import json
import random
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable

from .agent import Report, run_task
from .executor import DEFAULT_MAX_RETRIES
from .llm import LLMClient
from .scenario import SCENARIOS, Scenario
from .scripted import REFERENCES
from .service import FAULT_KINDS, WRITE_TOOLS

DEFAULT_RATE = 0.25
DEFAULT_SEEDS = 10


def writes_per_tool(scenario: str) -> dict[str, int]:
    """How many times the scenario's reference calls each write tool (D34)."""
    counts: dict[str, int] = {}
    for resp in REFERENCES[scenario]:
        for call in resp.tool_calls:
            if call.name in WRITE_TOOLS:
                counts[call.name] = counts.get(call.name, 0) + 1
    return counts


def fault_schedule(scenario: str, seed: int, rate: float = DEFAULT_RATE,
                   kinds: Iterable[str] = FAULT_KINDS,
                   max_retries: int = DEFAULT_MAX_RETRIES) -> dict[tuple[str, int], str]:
    """A seeded fault plan. Seed 0 is clean. Otherwise every attempt number a
    write tool can reach (its writes in the reference times 1 + max_retries)
    gets a fault with probability `rate`, of a kind drawn from `kinds` (D33)."""
    kinds = tuple(kinds)
    if seed == 0 or not kinds or rate <= 0:
        return {}
    rng = random.Random(f"{scenario}|{seed}")  # str seeds are stable across runs
    plan: dict[tuple[str, int], str] = {}
    for tool, n in sorted(writes_per_tool(scenario).items()):
        for attempt in range(1, n * (1 + max_retries) + 1):
            if rng.random() < rate:
                plan[(tool, attempt)] = rng.choice(kinds)
    return plan


@dataclass
class Row:
    scenario: str
    guard: bool
    runs: int = 0
    passed: int = 0
    dup_runs: int = 0
    missing_runs: int = 0
    duplicates: int = 0   # extra copies of expected effects (x3 counts as 2)
    missing: int = 0
    unknown: int = 0
    escalations: int = 0
    score_sum: int = 0
    failed_seeds: list[int] = field(default_factory=list)
    dup_seeds: list[int] = field(default_factory=list)

    def add(self, seed: int, r: Report) -> None:
        self.add_record(seed, r.to_dict())

    def add_record(self, seed: int, d: dict[str, Any]) -> None:
        """Fold one run in from its JSON report, so a recorded file rebuilds the
        same row as the live eval (D37)."""
        check = d.get("check") or {}
        self.runs += 1
        self.passed += bool(d.get("passed"))
        extra = sum(int(x.rsplit(" x", 1)[1]) - 1 for x in check.get("duplicates", []))
        self.duplicates += extra
        self.dup_runs += extra > 0
        missing = check.get("missing", [])
        self.missing += len(missing)
        self.missing_runs += bool(missing)
        self.unknown += (d.get("journal_counts") or {}).get("unknown", 0)
        self.escalations += len(d.get("escalations") or [])
        self.score_sum += (d.get("grade") or {}).get("score", 0)
        if not d.get("passed"):
            self.failed_seeds.append(seed)
        if extra:
            self.dup_seeds.append(seed)

    def merge(self, other: "Row") -> None:
        for f in ("runs", "passed", "dup_runs", "missing_runs", "duplicates", "missing",
                  "unknown", "escalations", "score_sum"):
            setattr(self, f, getattr(self, f) + getattr(other, f))

    @staticmethod
    def _rate(n: int, d: int) -> float:
        return round(n / d, 3) if d else 0.0

    @property
    def pass_rate(self) -> float:
        return self._rate(self.passed, self.runs)

    @property
    def mean_score(self) -> float:
        return round(self.score_sum / self.runs, 2) if self.runs else 0.0

    def to_dict(self) -> dict[str, Any]:
        return {"scenario": self.scenario, "guard": self.guard, "runs": self.runs,
                "passed": self.passed, "pass_rate": self.pass_rate,
                "dup_runs": self.dup_runs,
                "dup_rate": self._rate(self.dup_runs, self.runs),
                "missing_runs": self.missing_runs,
                "missing_rate": self._rate(self.missing_runs, self.runs),
                "duplicates": self.duplicates, "missing": self.missing,
                "unknown": self.unknown, "escalations": self.escalations,
                "mean_score": self.mean_score, "failed_seeds": self.failed_seeds,
                "dup_seeds": self.dup_seeds}


@dataclass
class Summary:
    model: str
    seeds: int
    rate: float
    kinds: tuple[str, ...]
    rows: list[Row]
    pager_probe: bool = True

    def total(self, guard: bool) -> Row:
        tot = Row("ALL", guard)
        for row in self.rows:
            if row.guard == guard:
                tot.merge(row)
        return tot

    @property
    def guarded_duplicates(self) -> int:
        return self.total(True).duplicates

    def ok(self, min_pass_rate: float = 0.0) -> bool:
        """The invariant (no duplicate with the guard on) and the pass rate floor."""
        g = self.total(True)
        return g.duplicates == 0 and g.pass_rate >= min_pass_rate

    def to_dict(self) -> dict[str, Any]:
        return {"model": self.model, "seeds": self.seeds, "rate": self.rate,
                "kinds": list(self.kinds), "pager_probe": self.pager_probe,
                "rows": [r.to_dict() for r in self.rows],
                "totals": [self.total(True).to_dict(), self.total(False).to_dict()],
                "guarded_duplicates": self.guarded_duplicates}

    def _all_rows(self) -> list[Row]:
        return self.rows + [self.total(True), self.total(False)]

    def lines(self) -> list[str]:
        out = [f"eval model {self.model}: {self.seeds} seeds per scenario (seed 0 clean), "
               f"fault rate {self.rate}, kinds {', '.join(self.kinds)}, "
               f"pager probe {'on' if self.pager_probe else 'off'}"]
        for r in self._all_rows():
            out.append(f"  {r.scenario:18} guard {'on ' if r.guard else 'off'} "
                       f"pass {r.passed}/{r.runs} ({r.pass_rate:.0%}), "
                       f"dup runs {r.dup_runs}, missing runs {r.missing_runs}, "
                       f"dup effects {r.duplicates}, missing effects {r.missing}, "
                       f"unknown {r.unknown}, escalated {r.escalations}, "
                       f"rubric {r.mean_score}/4")
        verdict = ("holds" if self.guarded_duplicates == 0
                   else f"BROKEN ({self.guarded_duplicates} duplicated effects)")
        out.append(f"  invariant (no duplicate with the guard on): {verdict}")
        return out

    def markdown(self) -> str:
        head = (f"Model `{self.model}`, {self.seeds} seeds per scenario (seed 0 clean), "
                f"fault rate {self.rate}, kinds {', '.join(self.kinds)}, "
                f"pager probe {'on' if self.pager_probe else 'off'}.\n\n"
                "| scenario | guard | pass | pass rate | runs with a duplicate | "
                "runs with a missing write | duplicated effects | missing effects | "
                "unknown | escalated | rubric |\n"
                "|---|---|---|---|---|---|---|---|---|---|---|")
        body = [f"| {r.scenario} | {'on' if r.guard else 'off'} | {r.passed}/{r.runs} | "
                f"{r.pass_rate:.0%} | {r.dup_runs} | {r.missing_runs} | {r.duplicates} | "
                f"{r.missing} | {r.unknown} | {r.escalations} | {r.mean_score}/4 |"
                for r in self._all_rows()]
        return "\n".join([head, *body])


def evaluate(make_client: Callable[[str], LLMClient], model: str = "fake",
             scenarios: Iterable[str] | None = None, seeds: int = DEFAULT_SEEDS,
             rate: float = DEFAULT_RATE, kinds: Iterable[str] = FAULT_KINDS,
             record: Callable[[dict[str, Any]], None] | None = None,
             pager_probe: bool = True) -> Summary:
    """Run every scenario on seeds 0..seeds-1, guard on and off. `make_client`
    gets the scenario name and returns a fresh client for one run. With
    `pager_probe` False the pager cannot be read back, so a lost page is
    escalated instead of probed (D26)"""
    kinds = tuple(kinds)
    rows: list[Row] = []
    for name in (list(scenarios) if scenarios else sorted(SCENARIOS)):
        scenario: Scenario = SCENARIOS[name]
        on, off = Row(name, True), Row(name, False)
        for seed in range(seeds):
            faults = fault_schedule(name, seed, rate, kinds)
            for row in (on, off):
                r = run_task(make_client(name), scenario, faults=faults, guard=row.guard,
                             run_id=f"eval-{name}-{seed}", pager_probe=pager_probe)
                row.add(seed, r)
                if record is not None:
                    d = r.to_dict()
                    d.update(model=model, seed=seed, rate=rate, kinds=list(kinds),
                             pager_probe=pager_probe)
                    record(d)
        rows += [on, off]
    return Summary(model, seeds, rate, kinds, rows, pager_probe)


def summary_json(s: Summary) -> str:
    return json.dumps(s.to_dict(), sort_keys=True)


class RecordError(ValueError):
    """A recorded eval file that cannot be read back (report exit 2)."""


def load_records(paths: Iterable[Any]) -> list[dict[str, Any]]:
    """Every JSON line of the given eval record files, in file order."""
    records: list[dict[str, Any]] = []
    for path in paths:
        try:
            text = open(path, encoding="utf-8").read()
        except OSError as exc:
            raise RecordError(f"cannot read {path}: {exc.strerror}") from exc
        for n, line in enumerate(text.splitlines(), 1):
            if not line.strip():
                continue
            try:
                d = json.loads(line)
            except json.JSONDecodeError as exc:
                raise RecordError(f"{path}:{n}: not JSON ({exc.msg})") from exc
            if not isinstance(d, dict) or "scenario" not in d or "guard" not in d:
                raise RecordError(f"{path}:{n}: not a run report (no scenario or guard)")
            records.append(d)
    return records


def summaries_from_records(records: Iterable[dict[str, Any]]) -> list[Summary]:
    """Rebuild one Summary per model from recorded run reports (D37).

    A record without `seed` counts as seed 0 and one without `model` as
    "unknown". Rate, kinds and the probe flag come from the first record of
    the model that has them (files recorded before day 7 lack them: shown as
    unknown). If a (model, scenario, seed, guard) run was recorded twice, the
    last record wins, so rerunning the baseline into the same file does not
    count a seed twice."""
    latest: dict[tuple[str, str, int, bool], dict[str, Any]] = {}
    meta: dict[str, dict[str, Any]] = {}
    for d in records:
        model = str(d.get("model") or "unknown")
        key = (model, d["scenario"], int(d.get("seed", 0)), bool(d["guard"]))
        latest.pop(key, None)
        latest[key] = d
        m = meta.setdefault(model, {})
        for f in ("rate", "kinds", "pager_probe"):
            if f in d and f not in m:
                m[f] = d[f]
    out: list[Summary] = []
    for model in sorted(meta):
        keys = sorted(k for k in latest if k[0] == model)
        rows: list[Row] = []
        for name in sorted({k[1] for k in keys}):
            for guard in (True, False):
                row = Row(name, guard)
                for k in keys:
                    if k[1] == name and k[3] == guard:
                        row.add_record(k[2], latest[k])
                if row.runs:
                    rows.append(row)
        seeds = len({k[2] for k in keys})
        m = meta[model]
        out.append(Summary(model, seeds, m.get("rate", "unknown"),
                           tuple(m.get("kinds") or ("unknown",)), rows,
                           bool(m.get("pager_probe", True))))
    return out
