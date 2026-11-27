"""The worker loop and the handoff gate (D8, D9).

The worker gets the brief, the requirement sentences and four tools. When it
calls finish, the supervisor decides whether the handoff is accepted:

* mode "prompt": the requirements live only in the prompt; finish is accepted.
  This is the baseline the research describes (rules written down, not run).
* mode "ledger": the host runs every requirement's check on the workspace. If
  any fails, finish is answered with the failing ids and evidence and the
  worker continues, up to max_rounds check rounds.

The verdict never trusts the supervisor: a fresh acceptance ledger is run on
the final workspace, so a prompt mode run that was accepted with broken work
is reported as a false accept.

With a drafted ledger (day 2, D15) the supervisor and the worker's prompt use
the requirements a drafter model wrote, while the verdict still uses the
scenario's hidden acceptance ledger. Ledger mode refuses to start on a draft
with no enforced check, since an empty ledger would accept anything (D16).
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from typing import Any

from .drafting import Draft, draft_json
from .ledger import Ledger, Requirement
from .llm import LLMClient, LLMResponse, ToolCall
from .scenario import Scenario
from .workspace import PathError, Workspace

PROMPT, LEDGER = "prompt", "ledger"
MODES = (PROMPT, LEDGER)

TOOLS = [
    {"type": "function", "function": {
        "name": "list_files", "description": "List every file in the workspace.",
        "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {
        "name": "read_file", "description": "Read one text file from the workspace.",
        "parameters": {"type": "object", "properties": {"path": {"type": "string"}},
                       "required": ["path"]}}},
    {"type": "function", "function": {
        "name": "write_file",
        "description": "Create or replace a whole text file in the workspace.",
        "parameters": {"type": "object", "properties": {
            "path": {"type": "string"}, "content": {"type": "string"}},
            "required": ["path", "content"]}}},
    {"type": "function", "function": {
        "name": "finish", "description": "Hand off the work with a short summary.",
        "parameters": {"type": "object", "properties": {"summary": {"type": "string"}},
                       "required": ["summary"]}}},
]


def system_prompt(scenario: Scenario, requirements: list[Requirement] | None = None) -> str:
    reqs = "\n".join(f"{r.id}. {r.text}" for r in (requirements or scenario.requirements))
    return (
        "You are a careful worker agent. You can only change the workspace through the tools.\n"
        f"Task: {scenario.brief}\n"
        f"Requirements:\n{reqs}\n"
        "Read the files you need, write complete file contents, and call finish with a short "
        "summary when every requirement is met."
    )


@dataclass
class Report:
    scenario: str
    mode: str
    model: str
    ledger: str = "given"       # given (scenario requirements) or drafted (D15)
    end: str = ""               # accepted, rejected, max_turns, no_ledger
    turns: int = 0              # model calls
    steps: int = 0              # tool calls executed
    rounds: int = 0             # supervisor check rounds
    rejections: int = 0         # handoffs sent back
    refused: int = 0            # tool calls refused (bad path, unknown tool, bad args)
    writes: int = 0
    summary: str = ""
    passed: bool = False
    false_accept: bool = False
    acceptance: list[dict] = field(default_factory=list)
    supervisor: list[dict] = field(default_factory=list)
    trace: list[str] = field(default_factory=list)
    files: dict[str, str] = field(default_factory=dict)
    draft: dict | None = None
    events: list[dict] = field(default_factory=list)   # day 4 (D24): the replayable run log
    reference_steps: int = 0    # day 5 (D32): what the rubric measures steps against
    max_rounds: int = 0


def _short(value: Any, n: int = 60) -> str:
    s = value if isinstance(value, str) else json.dumps(value, sort_keys=True)
    s = s.replace("\n", "\\n")
    return s if len(s) <= n else s[: n - 3] + "..."


def prompt_digest(messages: list[dict]) -> str:
    """Short sha256 of what the model was sent at one turn (D25)."""
    blob = json.dumps(messages, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:16]


def _do_tool(call: ToolCall, ws: Workspace, report: Report) -> str:
    args = call.arguments if isinstance(call.arguments, dict) else {}
    try:
        if call.name == "list_files":
            return "\n".join(ws.list()) or "(empty)"
        if call.name == "read_file":
            text = ws.read(args.get("path", ""))
            if text is None:
                report.refused += 1
                return f"error: no such file {args.get('path')!r}"
            return text
        if call.name == "write_file":
            content = args.get("content")
            if not isinstance(content, str):
                report.refused += 1
                return "error: write_file needs path and content strings"
            p = ws.write(args.get("path", ""), content)
            report.writes += 1
            return f"wrote {p} ({len(content)} chars, {len(content.splitlines())} lines)"
    except PathError as exc:
        report.refused += 1
        return f"error: {exc}"
    report.refused += 1
    return f"error: unknown tool {call.name!r}"


def run_task(scenario: Scenario, client: LLMClient, mode: str = LEDGER, max_turns: int = 16,
             max_rounds: int = 3, model: str = "fake", draft: Draft | None = None) -> Report:
    if mode not in MODES:
        raise ValueError(f"mode must be one of {MODES}")
    ws = Workspace.from_files(scenario.files)
    reqs = list(draft.requirements) if draft is not None else list(scenario.requirements)
    supervisor = Ledger(reqs)
    report = Report(scenario=scenario.name, mode=mode, model=model,
                    ledger="drafted" if draft is not None else "given",
                    reference_steps=scenario.reference_steps, max_rounds=max_rounds)
    if draft is not None:
        report.draft = draft_json(draft)
        if mode == LEDGER and not draft.enforced:
            report.end = "no_ledger"   # D16: nothing to enforce, so nothing is accepted
    messages: list[dict] = [
        {"role": "system", "content": system_prompt(scenario, reqs)},
        {"role": "user", "content": "Start the task."},
    ]
    while not report.end:
        if report.turns >= max_turns:
            report.end = "max_turns"
            break
        report.turns += 1
        digest = prompt_digest(messages)
        resp: LLMResponse = client.chat(messages, TOOLS)
        report.events.append({"t": "model", "turn": report.turns, "prompt": digest,
                              "content": resp.content,
                              "calls": [{"name": c.name, "args": c.arguments} for c in resp.tool_calls]})
        messages.append({"role": "assistant", "content": resp.content,
                         "tool_calls": [{"function": {"name": c.name, "arguments": c.arguments}}
                                        for c in resp.tool_calls]})
        if not resp.tool_calls:
            messages.append({"role": "user", "content":
                             "Use the tools to do the task, then call finish."})
            continue
        for call in resp.tool_calls:
            report.steps += 1
            rounds_before = supervisor.rounds
            if call.name == "finish":
                summary = str((call.arguments or {}).get("summary", ""))
                reply = _handoff(summary, ws, supervisor, report, mode, max_rounds)
            else:
                reply = _do_tool(call, ws, report)
            report.events.append({"t": "tool", "step": report.steps, "name": call.name,
                                  "args": call.arguments, "result": reply})
            if supervisor.rounds != rounds_before:
                report.events.append({"t": "round", "step": report.steps, "round": supervisor.rounds,
                                      "status": {rid: e.status for rid, e in supervisor.entries.items()}})
            report.trace.append(f"{report.steps:>2} {call.name}({_short(call.arguments)}) -> {_short(reply)}")
            messages.append({"role": "tool", "content": reply})
            if report.end:
                break
    acceptance = Ledger(list(scenario.requirements))
    acceptance.check_all(ws)
    report.acceptance = acceptance.to_json()
    report.supervisor = supervisor.to_json()
    report.rounds = supervisor.rounds
    report.passed = report.end == "accepted" and acceptance.all_met()
    report.false_accept = report.end == "accepted" and not acceptance.all_met()
    report.files = dict(ws.files)
    report.events.append({"t": "end", "end": report.end, "turns": report.turns, "steps": report.steps,
                          "rounds": report.rounds, "rejections": report.rejections,
                          "refused": report.refused, "writes": report.writes})
    return report


def _handoff(summary: str, ws: Workspace, supervisor: Ledger, report: Report,
             mode: str, max_rounds: int) -> str:
    report.summary = summary
    if mode == PROMPT:
        report.end = "accepted"
        return "handoff accepted"
    supervisor.check_all(ws)
    if supervisor.all_met():
        report.end = "accepted"
        return f"handoff accepted: all {len(supervisor.entries)} requirement checks passed"
    if supervisor.rounds >= max_rounds:
        report.end = "rejected"
        return supervisor.rejection_message() + f"\nNo check rounds left ({max_rounds})."
    report.rejections += 1
    return supervisor.rejection_message()


def report_lines(r: Report) -> list[str]:
    verdict = "PASS" if r.passed else "FAIL"
    out = [f"{verdict} {r.scenario} mode={r.mode} ledger={r.ledger} model={r.model} end={r.end}",
           f"turns {r.turns}, steps {r.steps}, check rounds {r.rounds}, rejections {r.rejections}, "
           f"refused {r.refused}, writes {r.writes}"]
    from .rubric import grade, grade_line
    out.append(grade_line(grade(r)))
    if r.false_accept:
        out.append("FALSE ACCEPT: the handoff was accepted but the acceptance checks fail")
    if r.end == "no_ledger":
        out.append("NO LEDGER: the drafted ledger has no enforced check, so ledger mode did not start")
    if r.draft is not None:
        d = r.draft
        out.append(f"drafted ledger: {len(d['requirements'])} requirement(s), enforced {d['enforced']}, "
                   f"prompt only {len(d['prompt_only'])}, rejected {len(d['rejected'])}, "
                   f"covers {len(d['covered'])}/{len(d['covered']) + len(d['missed'])} hidden"
                   + (f", missed {', '.join(d['missed'])}" if d["missed"] else ""))
    out.append("acceptance:")
    for a in r.acceptance:
        out.append(f"  {a['id']} [{a['status']}] {a['evidence']}")
    if r.mode == LEDGER and r.rounds:
        out.append("supervisor rounds: " + ", ".join(
            f"{a['id']}:" + "/".join(h[1] for h in a["history"]) for a in r.supervisor))
    out.append("trace:")
    out.extend("  " + t for t in r.trace)
    if r.summary:
        out.append(f"summary: {r.summary}")
    return out


def report_json(r: Report, include_files: bool = False) -> dict:
    d = {k: getattr(r, k) for k in ("scenario", "mode", "model", "ledger", "draft", "end", "turns", "steps", "rounds",
                                     "rejections", "refused", "writes", "summary", "passed",
                                     "false_accept", "acceptance", "supervisor", "trace")}
    from .rubric import grade, grade_json
    d["grade"] = grade_json(grade(r))
    if include_files:
        d["files"] = r.files
    return d
