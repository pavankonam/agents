"""Model drafted ledgers (D12 to D16).

Before the worker starts, a drafter model turns the brief into requirements
through a `propose_requirement` tool. Each proposal is a sentence plus an
optional check. The host validates the check with the same `make_check` as
the scenario's own checks (D5):

* a valid check is accepted and gets the next id (D1, D2, ...),
* a malformed check, an empty sentence, a duplicate check or a proposal past
  the cap is rejected with the reason, and the drafter may try again,
* a proposal without a check is recorded as prompt only: it stays in the
  ledger as `unenforced` and the host says so in its reply.

Coverage is then measured against the scenario's hidden acceptance ledger,
statically (no workspace needed): a hidden requirement is covered when at
least one drafted check is at least as strict on the same file (D14). Hidden
requirements no drafted check covers are the gap: in ledger mode the
supervisor cannot reject work that breaks them, so they can still end in a
false accept, which the fresh acceptance ledger (D8) reports.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

from .checks import Check, make_check
from .ledger import Requirement
from .llm import LLMClient, ToolCall
from .scenario import Scenario
from .workspace import PathError, Workspace

MAX_PROPOSALS = 20

DRAFT_TOOLS = [
    {"type": "function", "function": {
        "name": "list_files", "description": "List every file in the workspace.",
        "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {
        "name": "read_file", "description": "Read one text file from the workspace.",
        "parameters": {"type": "object", "properties": {"path": {"type": "string"}},
                       "required": ["path"]}}},
    {"type": "function", "function": {
        "name": "propose_requirement",
        "description": ("Add one requirement to the ledger: a short sentence plus a check the host "
                        "can run on the final files. Check kinds: exists (path), contains (path, "
                        "value: string or list of strings), absent (path, value: string), regex "
                        "(path, value: pattern), json_equals (path, value: {key, equals}), "
                        "max_lines (path, value: integer). Omit check only if no kind fits; the "
                        "rule is then prompt only and nothing enforces it."),
        "parameters": {"type": "object", "properties": {
            "text": {"type": "string"},
            "check": {"type": "object", "properties": {
                "kind": {"type": "string"}, "path": {"type": "string"}, "value": {}}}},
            "required": ["text"]}}},
    {"type": "function", "function": {
        "name": "done_drafting", "description": "Finish the ledger.",
        "parameters": {"type": "object", "properties": {}}}},
]


def draft_prompt(scenario: Scenario) -> str:
    return (
        "You write the acceptance ledger for a task another agent will do. Do not do the task.\n"
        f"Task: {scenario.brief}\n"
        "Read the files you need, then call propose_requirement once per requirement, each with "
        "a check the host can run on the files after the work is done. Cover every fact the "
        "finished work must have and every thing it must not break. Call done_drafting when the "
        "ledger is complete."
    )


@dataclass
class Draft:
    scenario: str
    requirements: list[Requirement] = field(default_factory=list)
    rejected: list[dict] = field(default_factory=list)   # {"proposal": ..., "reason": ...}
    turns: int = 0
    end: str = ""          # done, max_turns
    covered: dict[str, list[str]] = field(default_factory=dict)   # hidden id -> drafted ids
    missed: list[str] = field(default_factory=list)               # hidden ids nothing covers
    trace: list[str] = field(default_factory=list)

    @property
    def enforced(self) -> list[Requirement]:
        return [r for r in self.requirements if r.check is not None]

    @property
    def prompt_only(self) -> list[Requirement]:
        return [r for r in self.requirements if r.check is None]

    def coverage(self) -> float:
        total = len(self.covered) + len(self.missed)
        return len(self.covered) / total if total else 0.0


def _as_list(value: Any) -> list:
    return list(value) if isinstance(value, list) else [value]


def covers(drafted: Check, hidden: Check) -> bool:
    """Is the drafted check at least as strict as the hidden one on the same file? (D14)

    Every kind fails when the file is missing, so any drafted check on the
    path covers a hidden `exists`. `contains` needs every hidden value,
    `max_lines` a limit no higher, the rest an equal value.
    """
    if drafted.path != hidden.path:
        return False
    if hidden.kind == "exists":
        return True
    if drafted.kind != hidden.kind:
        return False
    if hidden.kind == "contains":
        return set(_as_list(hidden.value)) <= set(_as_list(drafted.value))
    if hidden.kind == "max_lines":
        return drafted.value <= hidden.value
    return drafted.value == hidden.value


def measure_coverage(draft: Draft, hidden: list[Requirement]) -> None:
    draft.covered, draft.missed = {}, []
    for h in hidden:
        if h.check is None:
            continue
        ids = [d.id for d in draft.enforced if covers(d.check, h.check)]
        if ids:
            draft.covered[h.id] = ids
        else:
            draft.missed.append(h.id)


def _short(value: Any, n: int = 70) -> str:
    s = value if isinstance(value, str) else json.dumps(value, sort_keys=True)
    s = s.replace("\n", "\\n")
    return s if len(s) <= n else s[: n - 3] + "..."


def _propose(args: dict, draft: Draft) -> str:
    text = args.get("text")
    raw = args.get("check")
    if len(draft.requirements) >= MAX_PROPOSALS:
        reason = f"ledger is full ({MAX_PROPOSALS} requirements)"
    elif not isinstance(text, str) or not text.strip():
        reason = "text must be a non empty sentence"
    else:
        reason = ""
    check = None
    if not reason and raw not in (None, {}):
        try:
            check = make_check(raw)
        except ValueError as exc:
            reason = f"invalid check: {exc}"
    if not reason and check is not None and any(r.check == check for r in draft.requirements):
        reason = "duplicate check: the same kind, path and value is already in the ledger"
    if reason:
        draft.rejected.append({"proposal": {"text": text, "check": raw}, "reason": reason})
        return f"rejected: {reason}. Fix it and propose again."
    rid = f"D{len(draft.requirements) + 1}"
    draft.requirements.append(Requirement(rid, text.strip(), check))
    if check is None:
        return (f"recorded {rid} as prompt only: it has no check, so the host cannot enforce it. "
                "Add a check if any kind fits.")
    return f"accepted {rid}: {check.describe()}"


def draft_ledger(scenario: Scenario, client: LLMClient, max_turns: int = 30) -> Draft:
    """Run the drafter on the scenario's brief and starting files (read only)."""
    ws = Workspace.from_files(scenario.files)
    draft = Draft(scenario=scenario.name)
    messages: list[dict] = [{"role": "system", "content": draft_prompt(scenario)},
                            {"role": "user", "content": "Draft the ledger."}]
    while not draft.end:
        if draft.turns >= max_turns:
            draft.end = "max_turns"
            break
        draft.turns += 1
        resp = client.chat(messages, DRAFT_TOOLS)
        messages.append({"role": "assistant", "content": resp.content,
                         "tool_calls": [{"function": {"name": c.name, "arguments": c.arguments}}
                                        for c in resp.tool_calls]})
        if not resp.tool_calls:
            messages.append({"role": "user", "content":
                             "Use propose_requirement for each requirement, then done_drafting."})
            continue
        for call in resp.tool_calls:
            reply = _draft_tool(call, ws, draft)
            draft.trace.append(f"{call.name}({_short(call.arguments)}) -> {_short(reply)}")
            messages.append({"role": "tool", "content": reply})
            if draft.end:
                break
    measure_coverage(draft, list(scenario.requirements))
    return draft


def _draft_tool(call: ToolCall, ws: Workspace, draft: Draft) -> str:
    args = call.arguments if isinstance(call.arguments, dict) else {}
    if call.name == "done_drafting":
        draft.end = "done"
        return f"ledger closed with {len(draft.requirements)} requirement(s)"
    if call.name == "propose_requirement":
        return _propose(args, draft)
    try:
        if call.name == "list_files":
            return "\n".join(ws.list())
        if call.name == "read_file":
            text = ws.read(args.get("path", ""))
            return text if text is not None else f"error: no such file {args.get('path')!r}"
    except PathError as exc:
        return f"error: {exc}"
    return f"error: unknown tool {call.name!r} (drafting tools: list_files, read_file, " \
           "propose_requirement, done_drafting)"


def draft_lines(d: Draft) -> list[str]:
    total = len(d.covered) + len(d.missed)
    out = [f"draft {d.scenario}: end={d.end} turns={d.turns} requirements={len(d.requirements)} "
           f"(enforced {len(d.enforced)}, prompt only {len(d.prompt_only)}), rejected {len(d.rejected)}",
           f"coverage of the hidden acceptance ledger: {len(d.covered)}/{total}"
           + (f", missed {', '.join(d.missed)}" if d.missed else "")]
    for r in d.requirements:
        out.append(f"  {r.id} {r.text} | {r.check.describe() if r.check else 'prompt only'}")
    for hid, ids in d.covered.items():
        out.append(f"  covers {hid} <- {', '.join(ids)}")
    for rej in d.rejected:
        out.append(f"  rejected {_short(rej['proposal'])}: {rej['reason']}")
    return out


def draft_json(d: Draft) -> dict:
    return {"scenario": d.scenario, "end": d.end, "turns": d.turns,
            "requirements": [{"id": r.id, "text": r.text,
                              "check": r.check.to_dict() if r.check else None}
                             for r in d.requirements],
            "enforced": len(d.enforced), "prompt_only": [r.id for r in d.prompt_only],
            "rejected": d.rejected, "covered": d.covered, "missed": d.missed,
            "coverage": round(d.coverage(), 3)}
