"""Tools, the run state and the agent loop (D9, D12)."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .approval import SENSITIVE_TOOLS, ApprovalGate, Approver
from .executor import DEFAULT_MAX_RETRIES, Executor, canonical
from .journal import ActionJournal
from .llm import LLMClient
from .scenario import EffectCheck, Scenario, check_effects
from .service import READ_TOOLS, STATUSES, WRITE_TOOLS, ServiceError

S = {"type": "string"}


def _fn(name: str, desc: str, props: dict, required: list[str]) -> dict:
    return {"type": "function", "function": {
        "name": name, "description": desc,
        "parameters": {"type": "object", "properties": props, "required": required}}}


TOOLS = [
    _fn("list_tickets", "List every ticket with id, title, team and status.", {}, []),
    _fn("get_ticket", "Show one ticket with its comments.", {"ticket_id": S}, ["ticket_id"]),
    _fn("create_ticket", "Create a ticket. Returns the new ticket_id.",
        {"title": S, "team": S}, ["title", "team"]),
    _fn("add_comment", "Add a comment to a ticket.", {"ticket_id": S, "text": S},
        ["ticket_id", "text"]),
    _fn("send_notice", "Post a notice to a channel such as #incidents.",
        {"channel": S, "text": S}, ["channel", "text"]),
    _fn("set_status", "Set a ticket's status.",
        {"ticket_id": S, "status": {"type": "string", "enum": list(STATUSES)}},
        ["ticket_id", "status"]),
    _fn("finish", "Call once, when every step of the task is done.", {"summary": S},
        ["summary"]),
]
PARAMS = {t["function"]["name"]: t["function"]["parameters"] for t in TOOLS}

SYSTEM_PROMPT = """You are an operations assistant. You complete the task with the ops desk tools.

Rules:
- Every write (create_ticket, add_comment, send_notice, set_status) changes the real world.
  Do each write once. Never repeat a write that succeeded.
- Writes may time out. The system retries them safely for you. If a write reports an
  unknown outcome, do not send it again; mention it in your finish summary.
- Some writes need a human approval, which the system asks for. If a write is denied,
  do not ask for it again; mention it in your finish summary.
- Use the ticket_id that create_ticket returns for the later steps.
- You have at most {max_steps} tool calls. Call finish when the task is done.
  A plain text answer does not count as finishing."""


@dataclass
class ToolResult:
    ok: bool
    content: str
    done: bool = False


@dataclass
class Report:
    scenario: str
    guard: bool
    faults: dict[str, str]
    end_reason: str
    steps: list[str]
    summary: str
    effects: list[str]
    check: EffectCheck
    journal: list[str]
    journal_counts: dict[str, int]
    deduped: int
    retries: int
    replayed: int
    refused_steps: int
    approvals: list[str] = field(default_factory=list)
    approvals_asked: int = 0
    approvals_denied: int = 0
    approvals_refused: int = 0

    @property
    def finished(self) -> bool:
        return self.end_reason == "finished"

    @property
    def passed(self) -> bool:
        return self.finished and self.check.ok

    @property
    def unknown(self) -> int:
        return self.journal_counts.get("unknown", 0)

    def to_dict(self) -> dict[str, Any]:
        return {"scenario": self.scenario, "passed": self.passed, "guard": self.guard,
                "faults": self.faults, "end_reason": self.end_reason, "steps": self.steps,
                "summary": self.summary, "effects": self.effects,
                "check": self.check.to_dict(), "journal": self.journal,
                "journal_counts": self.journal_counts, "deduped": self.deduped,
                "retries": self.retries, "replayed": self.replayed,
                "refused_steps": self.refused_steps, "approvals": self.approvals,
                "approvals_asked": self.approvals_asked,
                "approvals_denied": self.approvals_denied,
                "approvals_refused": self.approvals_refused}


def fault_label(faults: dict[tuple[str, int], str]) -> dict[str, str]:
    return {f"{tool}:{n}": kind for (tool, n), kind in sorted(faults.items())}


class Run:
    """One run of one scenario: validates calls, routes writes through the executor."""

    def __init__(self, scenario: Scenario, faults: dict[tuple[str, int], str] | None = None,
                 guard: bool = True, run_id: str = "run-1", max_steps: int = 12,
                 max_retries: int = DEFAULT_MAX_RETRIES, journal_path: Path | None = None,
                 approver: Approver | None = None,
                 sensitive: tuple[str, ...] = SENSITIVE_TOOLS):
        self.scenario = scenario
        self.faults = dict(faults or {})
        self.service = scenario.make_service(self.faults)
        self.journal = ActionJournal(Path(journal_path) if journal_path else None)
        # the naive baseline gets the naive gate: approval per tool, not per action
        self.gate = (ApprovalGate(approver, sensitive=tuple(sensitive), bound=guard)
                     if approver is not None else None)
        self.executor = Executor(self.service, self.journal, run_id=run_id, guard=guard,
                                 max_retries=max_retries, gate=self.gate)
        self.max_steps = max_steps
        self.steps: list[str] = []
        self.refused = 0
        self.summary = ""
        self.end_reason = ""

    @property
    def done(self) -> bool:
        return bool(self.end_reason)

    def finish(self, reason: str) -> None:
        if not self.end_reason:
            self.end_reason = reason

    def _refuse(self, msg: str) -> ToolResult:
        self.refused += 1
        return ToolResult(False, msg)

    def call(self, name: str, args: dict[str, Any] | None) -> ToolResult:
        if self.done:
            return ToolResult(False, "the run has ended", done=True)
        if len(self.steps) >= self.max_steps:
            self.finish("step_limit")
            return ToolResult(False, f"step limit of {self.max_steps} reached", done=True)
        self.steps.append(name)
        if name not in PARAMS:
            return self._refuse(f"unknown tool {name!r}; tools: {', '.join(PARAMS)}")
        clean, problem = validate(name, args)
        if problem:
            return self._refuse(problem)
        if name == "finish":
            self.summary = clean["summary"]
            self.finish("finished")
            return ToolResult(True, "finished", done=True)
        if name in READ_TOOLS:
            try:
                data = (self.service.list_tickets() if name == "list_tickets"
                        else self.service.get_ticket(clean["ticket_id"]))
            except ServiceError as exc:
                return self._refuse(str(exc))
            return ToolResult(True, canonical(data))
        assert name in WRITE_TOOLS
        out = self.executor.write(name, clean)
        if not out.ok:
            self.refused += 1
        return ToolResult(out.ok, out.text)

    def report(self) -> Report:
        return Report(
            scenario=self.scenario.name, guard=self.executor.guard,
            faults=fault_label(self.faults), end_reason=self.end_reason or "no_finish",
            steps=list(self.steps), summary=self.summary,
            effects=[e.line() for e in self.service.effects],
            check=check_effects(self.scenario, self.service.effects),
            journal=[a.line() for a in self.journal.actions],
            journal_counts=self.journal.counts(), deduped=self.executor.deduped,
            retries=self.executor.retries, replayed=self.executor.replayed,
            refused_steps=self.refused,
            approvals=list(self.gate.log) if self.gate else [],
            approvals_asked=self.gate.asked if self.gate else 0,
            approvals_denied=self.gate.denied if self.gate else 0,
            approvals_refused=self.gate.refused if self.gate else 0)


def validate(name: str, args: Any) -> tuple[dict[str, Any], str]:
    """Keep declared string arguments, stripped. Returns (clean, problem)."""
    if args is None:
        args = {}
    if not isinstance(args, dict):
        return {}, f"{name}: arguments must be an object"
    params = PARAMS[name]
    clean: dict[str, Any] = {}
    for key in params["properties"]:
        if key in args:
            val = args[key]
            if not isinstance(val, str):
                return {}, f"{name}: {key} must be a string"
            clean[key] = val.strip()
    missing = [k for k in params["required"] if not clean.get(k)]
    if missing:
        return {}, f"{name}: missing {', '.join(missing)}"
    enum = params["properties"].get("status", {}).get("enum")
    if enum and "status" in clean and clean["status"] not in enum:
        return {}, f"{name}: status must be one of {', '.join(enum)}"
    return clean, ""


def run_task(llm: LLMClient, scenario: Scenario,
             faults: dict[tuple[str, int], str] | None = None, guard: bool = True,
             max_steps: int = 12, max_turns: int | None = None,
             max_retries: int = DEFAULT_MAX_RETRIES, journal_path: Path | None = None,
             run_id: str = "run-1", approver: Approver | None = None,
             sensitive: tuple[str, ...] = SENSITIVE_TOOLS) -> Report:
    run = Run(scenario, faults=faults, guard=guard, run_id=run_id, max_steps=max_steps,
              max_retries=max_retries, journal_path=journal_path, approver=approver,
              sensitive=sensitive)
    messages = [{"role": "system", "content": SYSTEM_PROMPT.format(max_steps=max_steps)},
                {"role": "user", "content": scenario.task}]
    for _ in range(max_turns if max_turns is not None else max_steps + 2):
        resp = llm.chat(messages, TOOLS)
        msg: dict = {"role": "assistant", "content": resp.content}
        if resp.tool_calls:
            msg["tool_calls"] = [{"function": {"name": c.name, "arguments": c.arguments}}
                                 for c in resp.tool_calls]
        messages.append(msg)
        if not resp.tool_calls:
            run.finish("no_finish")
            break
        for call in resp.tool_calls:
            res = run.call(call.name, call.arguments)
            text = res.content if res.ok else f"error: {res.content}"
            messages.append({"role": "tool", "tool_name": call.name, "content": text})
            if res.done:
                break
        if run.done:
            break
    run.finish("turn_limit")
    return run.report()


def report_lines(r: Report) -> list[str]:
    faults = ", ".join(f"{k}={v}" for k, v in r.faults.items()) or "none"
    lines = [f"scenario {r.scenario}: {'PASS' if r.passed else 'FAIL'} (end {r.end_reason}, "
             f"{len(r.steps)} steps, guard {'on' if r.guard else 'off'}, faults {faults})",
             f"  writes: deduped {r.deduped}, retries {r.retries}, replayed by service "
             f"{r.replayed}, unknown {r.unknown}, refused steps {r.refused_steps}"]
    if r.approvals:
        lines.append(f"  approvals: asked {r.approvals_asked}, denied {r.approvals_denied}, "
                     f"refused {r.approvals_refused}")
        lines += [f"  approval {a}" for a in r.approvals]
    lines += [f"  effect {e}" for e in r.effects]
    lines += [f"  journal {j}" for j in r.journal]
    lines += [f"  missing: {m}" for m in r.check.missing]
    lines += [f"  DUPLICATE: {d}" for d in r.check.duplicates]
    lines += [f"  unexpected: {u}" for u in r.check.unexpected]
    if r.summary:
        lines.append(f"  summary: {r.summary}")
    return lines


def report_json(r: Report, model: str = "") -> str:
    d = r.to_dict()
    d["model"] = model
    return json.dumps(d, sort_keys=True)
