"""Multi agent handoffs: planner, writer, reviewer (day 3, D18 to D22).

Three roles work on one workspace, one after another:

* planner: reads the starting files and writes PLAN.md (and only PLAN.md).
* writer: follows the plan and changes the task files (never PLAN.md).
* reviewer: cannot write. It reads the files and either approves the work or
  rejects it by naming one requirement id that fails.

Each handoff is gated by its own slice of the ledger (D19). In ledger mode the
planner's and writer's finish runs the checks of their slice on the host, as
in run_task. The reviewer's approve runs the reviewer slice, and a failing
check refuses the approval. A reviewer reject must name an id in the reviewer
slice whose check fails on the workspace right now (D20): anything else is
refused as unfounded. A valid reject sends the writer back with the evidence.

In prompt mode every handoff, approval and rejection is taken at its word.

The verdict is again a fresh acceptance ledger on the final files, over the
plan requirements and the scenario's requirements (D8, D21).
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .agent import LEDGER, MODES, PROMPT, TOOLS, _short
from .checks import make_check, run_check
from .ledger import Ledger, Requirement
from .llm import LLMClient, ToolCall
from .scenario import Scenario
from .workspace import PathError, Workspace, clean_path

PLANNER, WRITER, REVIEWER = "planner", "writer", "reviewer"
ROLES = (PLANNER, WRITER, REVIEWER)
PLAN_FILE = "PLAN.md"

REVIEW_TOOLS = [t for t in TOOLS if t["function"]["name"] in ("list_files", "read_file")] + [
    {"type": "function", "function": {
        "name": "approve", "description": "Approve the work. Only when every requirement holds.",
        "parameters": {"type": "object", "properties": {"summary": {"type": "string"}},
                       "required": ["summary"]}}},
    {"type": "function", "function": {
        "name": "reject",
        "description": "Send the work back to the writer, naming the one requirement id that fails.",
        "parameters": {"type": "object", "properties": {
            "id": {"type": "string"}, "reason": {"type": "string"}}, "required": ["id", "reason"]}}},
]


@dataclass(frozen=True)
class TeamSpec:
    """Plan requirements and which requirement ids gate each role's handoff (D19)."""
    plan: tuple[Requirement, ...]
    slices: dict[str, tuple[str, ...]]


def _req(rid, text, kind, path, value=None):
    return Requirement(rid, text, make_check({"kind": kind, "path": path, "value": value}))


TEAMS: dict[str, TeamSpec] = {
    "release_notes": TeamSpec(
        plan=(
            _req("P1", "Write PLAN.md.", "exists", PLAN_FILE),
            _req("P2", "The plan names every fix id and the version 1.4.0.", "contains", PLAN_FILE,
                 ["FIX-101", "FIX-107", "FIX-112", "1.4.0"]),
            _req("P3", "The plan names both files to change.", "contains", PLAN_FILE,
                 ["RELEASE_NOTES.md", "config.json"]),
            _req("P4", "The plan is at most 10 lines.", "max_lines", PLAN_FILE, 10),
        ),
        slices={
            PLANNER: ("P1", "P2", "P3", "P4"),
            WRITER: ("R1", "R2", "R3", "R4", "R5", "R6"),
            # the reviewer owns the integrity rule (R7) and re-checks the writer's slice
            REVIEWER: ("R1", "R2", "R3", "R4", "R5", "R6", "R7"),
        },
    ),
}


def team_requirements(scenario: Scenario, spec: TeamSpec) -> dict[str, Requirement]:
    reqs = {r.id: r for r in spec.plan}
    reqs.update({r.id: r for r in scenario.requirements})
    return reqs


def role_prompt(role: str, scenario: Scenario, spec: TeamSpec) -> str:
    task = "\n".join(f"{r.id}. {r.text}" for r in scenario.requirements)
    plan = "\n".join(f"{r.id}. {r.text}" for r in spec.plan)
    if role == PLANNER:
        return ("You are the planner in a team of three (planner, writer, reviewer). "
                "You do not do the task. Read the files you need and write a short plan to "
                f"{PLAN_FILE}; that is the only file you may write.\n"
                f"Task: {scenario.brief}\nTask requirements:\n{task}\n"
                f"Plan requirements:\n{plan}\nCall finish when the plan is written.")
    if role == WRITER:
        return ("You are the writer in a team of three (planner, writer, reviewer). "
                f"Read {PLAN_FILE} and follow it. You may write any file except {PLAN_FILE}.\n"
                f"Task: {scenario.brief}\nRequirements:\n{task}\n"
                "Write complete file contents and call finish when every requirement is met.")
    return ("You are the reviewer in a team of three (planner, writer, reviewer). "
            "You cannot change files. Read the files and check the work against the requirements.\n"
            f"Task: {scenario.brief}\nRequirements:\n{task}\n"
            "Call approve when every requirement holds. Otherwise call reject with the id of one "
            "requirement that fails and the reason.")


@dataclass
class RoleStats:
    turns: int = 0
    steps: int = 0
    rounds: int = 0
    rejections: int = 0     # handoffs (or approvals) sent back by the gate
    refused: int = 0        # bad paths, out of scope writes, unknown tools, bad args
    writes: int = 0

    def to_json(self) -> dict:
        return dict(self.__dict__)


@dataclass
class TeamReport:
    scenario: str
    mode: str
    model: str
    end: str = ""               # accepted, rejected, max_turns
    stopped_at: str = ""        # role that was active when the run ended
    roles: dict[str, RoleStats] = field(default_factory=lambda: {r: RoleStats() for r in ROLES})
    approvals_refused: int = 0  # reviewer approve refused by a failing check (ledger mode)
    review_rejections: int = 0  # reviewer rejects that sent the writer back
    unfounded: int = 0          # reviewer rejects refused: unknown id or a check that passes
    handoffs: list[str] = field(default_factory=list)
    passed: bool = False
    false_accept: bool = False
    acceptance: list[dict] = field(default_factory=list)
    trace: list[str] = field(default_factory=list)
    files: dict[str, str] = field(default_factory=dict)

    @property
    def rejections(self) -> int:
        return sum(s.rejections for s in self.roles.values())

    @property
    def refused(self) -> int:
        return sum(s.refused for s in self.roles.values())


class _Role:
    """One role's conversation. It persists, so a writer sent back keeps its history."""

    def __init__(self, name: str, client: LLMClient, prompt: str, tools: list[dict]):
        self.name, self.client, self.tools = name, client, tools
        self.messages: list[dict] = [{"role": "system", "content": prompt},
                                     {"role": "user", "content": "Start."}]


def _tool(role: str, call: ToolCall, ws: Workspace, st: RoleStats) -> str:
    args = call.arguments if isinstance(call.arguments, dict) else {}
    try:
        if call.name == "list_files":
            return "\n".join(ws.list()) or "(empty)"
        if call.name == "read_file":
            text = ws.read(args.get("path", ""))
            if text is None:
                st.refused += 1
                return f"error: no such file {args.get('path')!r}"
            return text
        if call.name == "write_file" and role != REVIEWER:
            content = args.get("content")
            if not isinstance(content, str):
                st.refused += 1
                return "error: write_file needs path and content strings"
            p = clean_path(args.get("path", ""))
            if role == PLANNER and p != PLAN_FILE:          # D22: write scope per role
                st.refused += 1
                return f"error: the planner may only write {PLAN_FILE}"
            if role == WRITER and p == PLAN_FILE:
                st.refused += 1
                return f"error: the writer may not change {PLAN_FILE}"
            ws.write(p, content)
            st.writes += 1
            return f"wrote {p} ({len(content)} chars, {len(content.splitlines())} lines)"
    except PathError as exc:
        st.refused += 1
        return f"error: {exc}"
    st.refused += 1
    return f"error: unknown tool {call.name!r} for the {role}"


def run_team(scenario: Scenario, clients: dict[str, LLMClient], mode: str = LEDGER,
             max_turns: int = 16, max_rounds: int = 3, model: str = "fake") -> TeamReport:
    """Planner, then writer, then reviewer; a valid reviewer reject loops back to the writer."""
    if mode not in MODES:
        raise ValueError(f"mode must be one of {MODES}")
    spec = TEAMS[scenario.name]
    reqs = team_requirements(scenario, spec)
    gates = {r: Ledger([reqs[i] for i in spec.slices[r]]) for r in ROLES}
    ws = Workspace.from_files(scenario.files)
    rep = TeamReport(scenario=scenario.name, mode=mode, model=model)
    roles = {r: _Role(r, clients[r], role_prompt(r, scenario, spec),
                      REVIEW_TOOLS if r == REVIEWER else TOOLS) for r in ROLES}

    role, note = PLANNER, None
    while not rep.end:
        outcome = _run_role(roles[role], ws, gates[role], reqs, spec, rep, mode, max_turns,
                            max_rounds, note)
        note = None
        if outcome == "done":
            nxt = WRITER if role == PLANNER else REVIEWER
            rep.handoffs.append(f"{role} -> {nxt}")
            role = nxt
        elif outcome.startswith("sent_back:"):
            note = outcome.split(":", 1)[1]
            rep.handoffs.append(f"{REVIEWER} -> {WRITER} ({note.splitlines()[0]})")
            role = WRITER
        elif outcome == "approved":
            rep.end = "accepted"
        else:
            rep.end = outcome
    rep.stopped_at = role
    acceptance = Ledger([*spec.plan, *scenario.requirements])
    acceptance.check_all(ws)
    rep.acceptance = acceptance.to_json()
    for r in ROLES:
        rep.roles[r].rounds = gates[r].rounds
    rep.passed = rep.end == "accepted" and acceptance.all_met()
    rep.false_accept = rep.end == "accepted" and not acceptance.all_met()
    rep.files = dict(ws.files)
    return rep


def _run_role(role: _Role, ws: Workspace, gate: Ledger, reqs: dict[str, Requirement],
              spec: TeamSpec, rep: TeamReport, mode: str, max_turns: int, max_rounds: int,
              note: str | None) -> str:
    """Run one role until it hands off. Returns done, approved, sent_back:<msg>, rejected or max_turns."""
    st = rep.roles[role.name]
    if note is not None:
        role.messages.append({"role": "user", "content": note})
    while True:
        if st.turns >= max_turns:
            return "max_turns"
        st.turns += 1
        resp = role.client.chat(role.messages, role.tools)
        role.messages.append({"role": "assistant", "content": resp.content,
                              "tool_calls": [{"function": {"name": c.name, "arguments": c.arguments}}
                                             for c in resp.tool_calls]})
        if not resp.tool_calls:
            role.messages.append({"role": "user", "content": "Use the tools, then hand off."})
            continue
        for call in resp.tool_calls:
            st.steps += 1
            outcome = None
            if role.name != REVIEWER and call.name == "finish":
                reply, outcome = _finish(gate, ws, st, mode, max_rounds)
            elif role.name == REVIEWER and call.name == "approve":
                reply, outcome = _approve(gate, ws, st, rep, mode, max_rounds)
            elif role.name == REVIEWER and call.name == "reject":
                reply, outcome = _reject(call, gate, ws, rep, mode, max_rounds)
            else:
                reply = _tool(role.name, call, ws, st)
            rep.trace.append(f"{role.name[:3]} {st.steps:>2} {call.name}({_short(call.arguments)})"
                             f" -> {_short(reply)}")
            role.messages.append({"role": "tool", "content": reply})
            if outcome is not None:
                return outcome


def _finish(gate: Ledger, ws: Workspace, st: RoleStats, mode: str, max_rounds: int):
    if mode == PROMPT:
        return "handoff accepted", "done"
    gate.check_all(ws)
    if gate.all_met():
        return f"handoff accepted: all {len(gate.entries)} checks of your slice passed", "done"
    if gate.rounds >= max_rounds:
        return gate.rejection_message() + f"\nNo check rounds left ({max_rounds}).", "rejected"
    st.rejections += 1
    return gate.rejection_message(), None


def _approve(gate: Ledger, ws: Workspace, st: RoleStats, rep: TeamReport, mode: str, max_rounds: int):
    if mode == PROMPT:
        return "approved", "approved"
    gate.check_all(ws)
    if gate.all_met():
        return f"approved: all {len(gate.entries)} checks of the review slice passed", "approved"
    failing = ", ".join(e.req.id for e in gate.failing())
    msg = (f"Approval refused (check round {gate.rounds}): failing on the host: {failing}. "
           "Reject with one of these ids instead.")
    if gate.rounds >= max_rounds:
        return msg + f" No check rounds left ({max_rounds}).", "rejected"
    st.rejections += 1
    rep.approvals_refused += 1
    return msg, None


def _reject(call: ToolCall, gate: Ledger, ws: Workspace, rep: TeamReport, mode: str, max_rounds: int):
    args = call.arguments if isinstance(call.arguments, dict) else {}
    rid = str(args.get("id", "")).strip()
    reason = str(args.get("reason", "")).strip()
    if mode == PROMPT:
        evidence = reason or "(no reason given)"
    else:
        entry = gate.entries.get(rid)
        if entry is None or entry.req.check is None:
            rep.unfounded += 1
            ids = ", ".join(gate.entries)
            return f"error: reject must name a requirement id of the review slice ({ids}); got {rid!r}", None
        res = run_check(entry.req.check, ws)
        if res.ok:
            rep.unfounded += 1
            return f"error: {rid} passes on the host ({res.evidence}); a reject needs a failing check", None
        evidence = res.evidence
    if rep.review_rejections >= max_rounds:
        return f"No review rounds left ({max_rounds}).", "rejected"
    rep.review_rejections += 1
    text = gate.entries[rid].req.text if rid in gate.entries else ""
    return ("rejection sent to the writer",
            f"sent_back:Reviewer rejected {rid}: {text} -> {evidence}"
            + (f"\nReviewer's reason: {reason}" if reason and mode == LEDGER else "")
            + "\nFix it, then call finish again.")


def team_lines(r: TeamReport) -> list[str]:
    out = [f"{'PASS' if r.passed else 'FAIL'} {r.scenario} team mode={r.mode} model={r.model} "
           f"end={r.end} at={r.stopped_at}",
           "handoffs: " + "; ".join(r.handoffs) if r.handoffs else "handoffs: none",
           f"review: approvals refused {r.approvals_refused}, rejections sent back "
           f"{r.review_rejections}, unfounded {r.unfounded}"]
    for name, s in r.roles.items():
        out.append(f"  {name}: turns {s.turns}, steps {s.steps}, rounds {s.rounds}, "
                   f"rejections {s.rejections}, refused {s.refused}, writes {s.writes}")
    if r.false_accept:
        out.append("FALSE ACCEPT: the team's work was approved but the acceptance checks fail")
    out.append("acceptance:")
    out.extend(f"  {a['id']} [{a['status']}] {a['evidence']}" for a in r.acceptance)
    out.append("trace:")
    out.extend("  " + t for t in r.trace)
    return out


def team_json(r: TeamReport, include_files: bool = False) -> dict:
    d = {k: getattr(r, k) for k in ("scenario", "mode", "model", "end", "stopped_at",
                                     "approvals_refused", "review_rejections", "unfounded",
                                     "handoffs", "passed", "false_accept", "acceptance", "trace")}
    d["kind"] = "team"
    d["roles"] = {k: v.to_json() for k, v in r.roles.items()}
    if include_files:
        d["files"] = r.files
    return d

