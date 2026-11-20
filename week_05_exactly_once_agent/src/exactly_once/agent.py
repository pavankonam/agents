"""Tools, the run state, the agent loop, crash and resume (D9, D12, D20 to D23)."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from .approval import SENSITIVE_TOOLS, ApprovalGate, Approver
from .executor import DEFAULT_MAX_RETRIES, Executor, canonical
from .journal import DONE, FAILED, UNKNOWN, ActionJournal, Crash
from .llm import LLMClient
from .rubric import Grade, grade
from .scenario import EffectCheck, Scenario, check_effects
from .service import READ_TOOLS, STATUSES, WRITE_TOOLS, OpsDesk, ServiceError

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
    _fn("page_oncall", "Page a team's on call engineer. The pager has no idempotency: "
        "every page that lands wakes someone.", {"team": S, "message": S},
        ["team", "message"]),
    _fn("list_pages", "List recent pages sent to a team.", {"team": S}, ["team"]),
    _fn("finish", "Call once, when every step of the task is done.", {"summary": S},
        ["summary"]),
]
PARAMS = {t["function"]["name"]: t["function"]["parameters"] for t in TOOLS}

SYSTEM_PROMPT = """You are an operations assistant. You complete the task with the ops desk tools.

Rules:
- Every write (create_ticket, add_comment, send_notice, set_status, page_oncall) changes
  the real world.
  Do each write once. Never repeat a write that succeeded.
- Writes may time out. The system retries them safely for you. If a write reports an
  unknown outcome, do not send it again; mention it in your finish summary.
- Some writes need a human approval, which the system asks for. If a write is denied,
  do not ask for it again; mention it in your finish summary.
- A page that was escalated to a human must not be sent again; mention it in your summary.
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
    crashed: str = ""       # why the run died, if it did (end reason "crashed")
    resumed: bool = False   # this run continued a crashed one from its journal
    reconciled: list[str] = field(default_factory=list)
    recovered: int = 0      # unsettled writes the desk showed as applied
    not_applied: int = 0    # unsettled writes the desk never applied
    probed: int = 0         # read backs of unkeyed writes (pager)
    escalations: list[str] = field(default_factory=list)  # a human must check these
    grade: Grade | None = None  # the rubric (D31); passed above stays the verdict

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
                "approvals_refused": self.approvals_refused, "crashed": self.crashed,
                "resumed": self.resumed, "reconciled": self.reconciled,
                "recovered": self.recovered, "not_applied": self.not_applied,
                "probed": self.probed, "escalations": self.escalations,
                "grade": self.grade.to_dict() if self.grade else None}


def fault_label(faults: dict[tuple[str, int], str]) -> dict[str, str]:
    return {f"{tool}:{n}": kind for (tool, n), kind in sorted(faults.items())}


class Run:
    """One run of one scenario: validates calls, routes writes through the executor."""

    def __init__(self, scenario: Scenario, faults: dict[tuple[str, int], str] | None = None,
                 guard: bool = True, run_id: str = "run-1", max_steps: int = 12,
                 max_retries: int = DEFAULT_MAX_RETRIES, journal_path: Path | None = None,
                 approver: Approver | None = None,
                 sensitive: tuple[str, ...] = SENSITIVE_TOOLS,
                 service: OpsDesk | None = None, crash_at: int | None = None,
                 resume: bool = False, pager_probe: bool = True):
        self.scenario = scenario
        self.service = (service if service is not None
                        else scenario.make_service(faults, pager_probe=pager_probe))
        self.faults = dict(self.service.faults)
        if resume:
            if journal_path is None:
                raise ValueError("resume needs the journal file of the crashed run")
            if crash_at is not None:
                raise ValueError("a resumed run cannot also inject a crash")
            path = Path(journal_path)
            self.journal = ActionJournal.load(path) if path.exists() else ActionJournal(path)
        else:
            self.journal = ActionJournal(Path(journal_path) if journal_path else None)
        self.journal.crash_at = crash_at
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
        self.crashed = ""
        self.resumed = resume
        # reconcile before the model is asked anything (D21)
        self.reconciled = self.executor.reconcile() if resume else []

    def resume_note(self) -> str:
        """What the model is told after a resume: done writes and writes not applied."""
        if not self.resumed or not self.executor.guard:
            return ""
        done = [a for a in self.journal.actions if a.status == DONE]
        failed = [a for a in self.journal.actions if a.status == FAILED]
        lines = ["This task was interrupted by a crash and is now resumed from the journal."]
        if done:
            lines.append("These writes already took effect. Do not repeat them:")
            lines += [f"- {a.tool} {canonical(a.args)} -> {canonical(a.result or {})}"
                      for a in done]
        if failed:
            lines.append("These writes were not applied; send them if the task still "
                         "needs them:")
            lines += [f"- {a.tool} {canonical(a.args)}" for a in failed]
        if not done and not failed:
            lines.append("No write had been sent yet.")
        lines.append("Continue with the remaining steps and call finish at the end.")
        return "\n".join(lines)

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
                if name == "list_tickets":
                    data = self.service.list_tickets()
                elif name == "list_pages":
                    data = self.service.list_pages(clean["team"])
                else:
                    data = self.service.get_ticket(clean["ticket_id"])
            except ServiceError as exc:
                return self._refuse(str(exc))
            return ToolResult(True, canonical(data))
        assert name in WRITE_TOOLS
        out = self.executor.write(name, clean)
        if not out.ok:
            self.refused += 1
        return ToolResult(out.ok, out.text)

    def _grade(self) -> Grade:
        end = self.end_reason or "no_finish"
        return grade(finished=end == "finished",
                     effects_ok=check_effects(self.scenario, self.service.effects).ok,
                     summary=self.summary, steps=len(self.steps),
                     reference_steps=self.scenario.reference_steps,
                     unknown=[(a.ref, a.tool, a.args) for a in self.journal.actions
                              if a.status == UNKNOWN])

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
            approvals_refused=self.gate.refused if self.gate else 0,
            crashed=self.crashed, resumed=self.resumed, reconciled=list(self.reconciled),
            recovered=self.executor.recovered, not_applied=self.executor.not_applied,
            probed=self.executor.probed, escalations=list(self.executor.escalations),
            grade=self._grade())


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
             sensitive: tuple[str, ...] = SENSITIVE_TOOLS, service: OpsDesk | None = None,
             crash_at: int | None = None, resume: bool = False,
             pager_probe: bool = True) -> Report:
    """Run one task. `crash_at` kills the run before that journal event (D20);
    `resume` continues a crashed run from `journal_path` on the same desk (D21)."""
    run = Run(scenario, faults=faults, guard=guard, run_id=run_id, max_steps=max_steps,
              max_retries=max_retries, journal_path=journal_path, approver=approver,
              sensitive=sensitive, service=service, crash_at=crash_at, resume=resume,
              pager_probe=pager_probe)
    note = run.resume_note()
    task = scenario.task + ("\n\n" + note if note else "")
    messages = [{"role": "system", "content": SYSTEM_PROMPT.format(max_steps=max_steps)},
                {"role": "user", "content": task}]
    try:
        _loop(llm, run, messages, max_turns if max_turns is not None else max_steps + 2)
    except Crash as exc:
        run.crashed = str(exc)
        run.finish("crashed")
    run.finish("turn_limit")
    return run.report()


def _loop(llm: LLMClient, run: Run, messages: list[dict], turns: int) -> None:
    for _ in range(turns):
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


def crash_and_resume(make_client: Callable[[], LLMClient], scenario: Scenario,
                     crash_at: int, journal_path: Path,
                     faults: dict[tuple[str, int], str] | None = None, guard: bool = True,
                     approver: Approver | None = None,
                     resume_approver: Approver | None = None, pager_probe: bool = True,
                     **kw: Any) -> tuple[Report, Report | None]:
    """Run until the crash, then resume in a "new process": a fresh client (the
    model's context is gone), the journal reloaded from its file and the same desk,
    which lives on the other side of the network (D20, D21). Returns both reports;
    the second is None when the crash point was never reached."""
    desk = scenario.make_service(faults, pager_probe=pager_probe)
    first = run_task(make_client(), scenario, guard=guard, journal_path=journal_path,
                     approver=approver, service=desk, crash_at=crash_at, **kw)
    if first.end_reason != "crashed":
        return first, None
    second = run_task(make_client(), scenario, guard=guard, journal_path=journal_path,
                      approver=resume_approver if resume_approver is not None else approver,
                      service=desk, resume=True, **kw)
    return first, second


def report_lines(r: Report) -> list[str]:
    faults = ", ".join(f"{k}={v}" for k, v in r.faults.items()) or "none"
    lines = [f"scenario {r.scenario}: {'PASS' if r.passed else 'FAIL'} (end {r.end_reason}, "
             f"{len(r.steps)} steps, guard {'on' if r.guard else 'off'}, faults {faults})",
             f"  writes: deduped {r.deduped}, retries {r.retries}, replayed by service "
             f"{r.replayed}, unknown {r.unknown}, probed {r.probed}, "
             f"refused steps {r.refused_steps}"]
    if r.crashed:
        lines.append(f"  crashed: {r.crashed}")
    if r.resumed:
        lines.append(f"  resumed: recovered {r.recovered}, not applied {r.not_applied}")
        lines += [f"  reconciled {x}" for x in r.reconciled]
    if r.approvals:
        lines.append(f"  approvals: asked {r.approvals_asked}, denied {r.approvals_denied}, "
                     f"refused {r.approvals_refused}")
        lines += [f"  approval {a}" for a in r.approvals]
    lines += [f"  ESCALATE: {x}" for x in r.escalations]
    lines += [f"  effect {e}" for e in r.effects]
    lines += [f"  journal {j}" for j in r.journal]
    lines += [f"  missing: {m}" for m in r.check.missing]
    lines += [f"  DUPLICATE: {d}" for d in r.check.duplicates]
    lines += [f"  unexpected: {u}" for u in r.check.unexpected]
    lines += [f"  OUT OF ORDER: {o}" for o in r.check.out_of_order]
    if r.grade:
        lines.append(f"  {r.grade.line()}")
        lines += [f"  not surfaced in the summary: {u}" for u in r.grade.unsurfaced]
    if r.summary:
        lines.append(f"  summary: {r.summary}")
    return lines


def report_json(r: Report, model: str = "") -> str:
    d = r.to_dict()
    d["model"] = model
    return json.dumps(d, sort_keys=True)
