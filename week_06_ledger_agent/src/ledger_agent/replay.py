"""Deterministic replay of recorded worker runs (day 4, D24 to D28).

A recording is JSONL: one header line (scenario, mode, ledger, limits, the
supervisor's requirements with their checks, a digest of every starting
file), then the run's events in order, then one final line with the end
state and the full final files.

    {"t": "header", ...}
    {"t": "model", "turn": 1, "prompt": "<sha>", "content": "", "calls": [...]}
    {"t": "tool", "step": 1, "name": "list_files", "args": {}, "result": "..."}
    {"t": "round", "step": 6, "round": 1, "status": {"R1": "met", ...}}
    {"t": "end", "end": "accepted", "turns": 6, "steps": 6, ...}
    {"t": "final", "passed": true, "false_accept": false, "files": {...}}

Replay never calls a model. A ReplayClient hands back the recorded model
replies in order, and the run goes through the same run_task as a live run,
so the host side (workspace, tools, checks, supervisor) is executed again
for real. The replayed events are compared with the recorded ones in order
and the first difference is reported with its turn or step. The final
files and the end state are compared too.

What makes a replay diverge: a changed check or requirement text (a round's
statuses or the rejection message change), a changed starting workspace (a
tool result changes), a changed prompt (the prompt digest of the next turn
changes), a lower step limit (the end changes), or a code change in any
tool. A recording made by a different version of the recording format is
refused (exit 2 in the CLI), not compared.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from .agent import MODES, Report, run_task
from .checks import make_check
from .drafting import Draft
from .ledger import Requirement
from .llm import LLMResponse, ToolCall
from .scenario import SCENARIOS, Scenario

FORMAT = 1


class RecordingError(ValueError):
    """A file that is not a recording this version can replay."""


def file_digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def _req_json(r: Requirement) -> dict:
    return {"id": r.id, "text": r.text, "check": r.check.to_dict() if r.check else None}


def recording(report: Report, scenario: Scenario, max_turns: int, max_rounds: int,
              requirements: list[Requirement] | None = None) -> list[dict]:
    """Build the recording lines for a finished run. `requirements` is what the
    supervisor used (the drafted ones for a drafted run, default the scenario's)."""
    if requirements is None:
        if report.draft is not None:
            requirements = [Requirement(d["id"], d["text"],
                                        make_check(d["check"]) if d["check"] else None)
                            for d in report.draft["requirements"]]
        else:
            requirements = list(scenario.requirements)
    header = {"t": "header", "format": FORMAT, "scenario": scenario.name, "mode": report.mode,
              "ledger": report.ledger, "model": report.model, "max_turns": max_turns,
              "max_rounds": max_rounds, "requirements": [_req_json(r) for r in requirements],
              "workspace": {p: file_digest(t) for p, t in sorted(scenario.files.items())}}
    final = {"t": "final", "end": report.end, "passed": report.passed,
             "false_accept": report.false_accept, "files": dict(sorted(report.files.items()))}
    return [header, *report.events, final]


def write_recording(path: str | Path, lines: list[dict]) -> None:
    with open(path, "w", encoding="utf-8") as fh:
        for line in lines:
            fh.write(json.dumps(line, sort_keys=True, ensure_ascii=False) + "\n")


def load_recording(path: str | Path) -> list[dict]:
    lines = []
    with open(path, encoding="utf-8") as fh:
        for n, raw in enumerate(fh, 1):
            if not raw.strip():
                continue
            try:
                lines.append(json.loads(raw))
            except json.JSONDecodeError as exc:
                raise RecordingError(f"line {n} is not JSON: {exc.msg}") from exc
    validate(lines)
    return lines


def validate(lines: list[dict]) -> None:
    if not lines or not isinstance(lines[0], dict) or lines[0].get("t") != "header":
        raise RecordingError("the first line must be the header")
    h = lines[0]
    if h.get("format") != FORMAT:
        raise RecordingError(f"recording format {h.get('format')!r}, this version replays {FORMAT}")
    if h.get("scenario") not in SCENARIOS:
        raise RecordingError(f"unknown scenario {h.get('scenario')!r}")
    if h.get("mode") not in MODES:
        raise RecordingError(f"unknown mode {h.get('mode')!r}")
    for key in ("max_turns", "max_rounds"):
        if not isinstance(h.get(key), int) or h[key] < 1:
            raise RecordingError(f"header {key} must be a positive integer")
    if lines[-1].get("t") != "final":
        raise RecordingError("the last line must be the final state (was the run cut off?)")
    for n, line in enumerate(lines[1:-1], 2):
        if line.get("t") not in ("model", "tool", "round", "end"):
            raise RecordingError(f"line {n} has unknown event type {line.get('t')!r}")


class ReplayClient:
    """Returns the recorded model replies in order. Never calls a model.

    When the run asks for more turns than were recorded it gets an empty
    reply marked as exhausted, so the extra turn shows up as a divergence
    instead of an exception (D26).
    """

    EXHAUSTED = "(replay: no recorded reply for this turn)"

    def __init__(self, model_events: list[dict]):
        self._events = list(model_events)
        self.used = 0

    def chat(self, messages: list[dict], tools: list[dict]) -> LLMResponse:
        if self.used >= len(self._events):
            self.used += 1
            return LLMResponse(content=self.EXHAUSTED)
        ev = self._events[self.used]
        self.used += 1
        return LLMResponse(content=ev.get("content", ""),
                           tool_calls=[ToolCall(c["name"], c.get("args") or {}) for c in ev.get("calls", [])])


@dataclass
class Divergence:
    index: int          # position in the event list (0 is the first event after the header)
    where: str          # "turn 3", "step 6", "end", "final"
    field: str          # what differs: prompt, result, status, end, files, ...
    recorded: Any
    replayed: Any

    def line(self) -> str:
        rec, rep = self.recorded, self.replayed
        at = ""
        if isinstance(rec, str) and isinstance(rep, str):
            # show both strings from just before the first differing character (D28)
            i = next((k for k, (x, y) in enumerate(zip(rec, rep)) if x != y), min(len(rec), len(rep)))
            start = max(0, i - 20)
            if start:
                at = f" (from char {start})"
                rec, rep = "..." + rec[start:], "..." + rep[start:]
        return (f"first divergence at event {self.index} ({self.where}), {self.field}{at}: "
                f"recorded {_clip(rec)} vs replayed {_clip(rep)}")


@dataclass
class ReplayResult:
    scenario: str
    mode: str
    ledger: str
    compared: int = 0                     # events compared before the first divergence
    divergence: Divergence | None = None
    files_differ: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)   # header facts that changed (informational)
    report: Report | None = None

    @property
    def identical(self) -> bool:
        return self.divergence is None and not self.files_differ


def _clip(value: Any, n: int = 80) -> str:
    s = value if isinstance(value, str) else json.dumps(value, sort_keys=True)
    s = s.replace("\n", "\\n")
    return repr(s if len(s) <= n else s[: n - 3] + "...")


def _where(ev: dict) -> str:
    if ev.get("t") == "model":
        return f"turn {ev.get('turn')}"
    if ev.get("t") in ("tool", "round"):
        return f"step {ev.get('step')}"
    return str(ev.get("t"))


def first_divergence(recorded: list[dict], replayed: list[dict]) -> tuple[int, Divergence | None]:
    """Compare two event lists in order. Returns (events equal before it, divergence or None)."""
    for i, (a, b) in enumerate(zip(recorded, replayed)):
        if a == b:
            continue
        if a.get("t") != b.get("t"):
            return i, Divergence(i, _where(a), "event", f"{a.get('t')} at {_where(a)}",
                                 f"{b.get('t')} at {_where(b)}")
        keys = [k for k in sorted(set(a) | set(b)) if a.get(k) != b.get(k)]
        k = keys[0]
        return i, Divergence(i, _where(a), k, a.get(k), b.get(k))
    n = min(len(recorded), len(replayed))
    if len(recorded) != len(replayed):
        longer = recorded if len(recorded) > len(replayed) else replayed
        ev = longer[n]
        return n, Divergence(n, _where(ev), "length",
                             f"{len(recorded)} events" if len(recorded) > n else "(no more events)",
                             f"{len(replayed)} events" if len(replayed) > n else "(no more events)")
    return n, None


def _supervisor_requirements(header: dict, scenario: Scenario) -> tuple[list[Requirement], Draft | None]:
    """A given ledger is rebuilt from the current scenario, so a changed check shows up.
    A drafted ledger is rebuilt from the recording, since no drafter runs on replay (D27)."""
    if header.get("ledger") == "drafted":
        reqs = [Requirement(d["id"], d["text"], make_check(d["check"]) if d.get("check") else None)
                for d in header["requirements"]]
        return reqs, Draft(scenario=scenario.name, requirements=reqs, end="replayed")
    return list(scenario.requirements), None


def replay(lines: list[dict], scenario: Scenario | None = None, max_turns: int | None = None,
           max_rounds: int | None = None) -> ReplayResult:
    """Re-run a recording without a model and compare. `scenario`, `max_turns` and
    `max_rounds` override what the recording says (used to show what a change breaks)."""
    validate(lines)
    header, final = lines[0], lines[-1]
    events = lines[1:-1]
    scenario = scenario or SCENARIOS[header["scenario"]]
    max_turns = max_turns or header["max_turns"]
    max_rounds = max_rounds or header["max_rounds"]
    reqs, draft = _supervisor_requirements(header, scenario)
    out = ReplayResult(scenario=scenario.name, mode=header["mode"], ledger=header.get("ledger", "given"))

    now = {p: file_digest(t) for p, t in sorted(scenario.files.items())}
    for p in sorted(set(now) | set(header.get("workspace", {}))):
        if now.get(p) != header.get("workspace", {}).get(p):
            out.notes.append(f"starting file {p} differs from the recording")
    if draft is None:
        was = {r["id"]: r for r in header.get("requirements", [])}
        for r in reqs:
            if was.get(r.id) != _req_json(r):
                out.notes.append(f"requirement {r.id} differs from the recording")
        for rid in sorted(set(was) - {r.id for r in reqs}):
            out.notes.append(f"requirement {rid} is no longer in the scenario")
    if max_turns != header["max_turns"] or max_rounds != header["max_rounds"]:
        out.notes.append(f"limits changed: max_turns {header['max_turns']} -> {max_turns}, "
                         f"max_rounds {header['max_rounds']} -> {max_rounds}")

    client = ReplayClient([e for e in events if e.get("t") == "model"])
    report = run_task(scenario, client, mode=header["mode"], max_turns=max_turns,
                      max_rounds=max_rounds, model=f"replay:{header.get('model', '')}", draft=draft)
    out.report = report
    out.compared, out.divergence = first_divergence(events, report.events)
    rec_files, got_files = final.get("files", {}), report.files
    out.files_differ = sorted(p for p in set(rec_files) | set(got_files) if rec_files.get(p) != got_files.get(p))
    if out.divergence is None:
        for key, got in (("passed", report.passed), ("false_accept", report.false_accept), ("end", report.end)):
            if final.get(key) != got:
                out.divergence = Divergence(len(events), "final", key, final.get(key), got)
                break
    if out.divergence is None and out.files_differ:
        p = out.files_differ[0]
        out.divergence = Divergence(len(events), "final", f"files[{p}]", rec_files.get(p), got_files.get(p))
    return out


def with_check(scenario: Scenario, rid: str, check: dict) -> Scenario:
    """A copy of the scenario with one requirement's check replaced (for tests and the quiz)."""
    reqs = tuple(Requirement(r.id, r.text, make_check(check)) if r.id == rid else r
                 for r in scenario.requirements)
    if all(r.id != rid for r in scenario.requirements):
        raise KeyError(rid)
    return replace(scenario, requirements=reqs)


def with_file(scenario: Scenario, path: str, content: str) -> Scenario:
    """A copy of the scenario with one starting file replaced."""
    return replace(scenario, files={**scenario.files, path: content})


def replay_lines(r: ReplayResult) -> list[str]:
    head = "IDENTICAL" if r.identical else "DIVERGED"
    out = [f"{head} {r.scenario} mode={r.mode} ledger={r.ledger}: "
           f"{r.compared} event(s) matched"]
    if r.divergence:
        out.append(r.divergence.line())
    if r.files_differ:
        out.append("final files differ: " + ", ".join(r.files_differ))
    out.extend("note: " + n for n in r.notes)
    if r.report is not None:
        rep = r.report
        out.append(f"replayed run: end={rep.end} passed={rep.passed} false_accept={rep.false_accept} "
                   f"turns {rep.turns}, steps {rep.steps}, rounds {rep.rounds}")
    return out


def replay_json(r: ReplayResult) -> dict:
    d = r.divergence
    return {"scenario": r.scenario, "mode": r.mode, "ledger": r.ledger, "identical": r.identical,
            "compared": r.compared, "files_differ": r.files_differ, "notes": r.notes,
            "divergence": None if d is None else {"index": d.index, "where": d.where, "field": d.field,
                                                   "recorded": d.recorded, "replayed": d.replayed},
            "end": r.report.end if r.report else None,
            "passed": r.report.passed if r.report else None}
