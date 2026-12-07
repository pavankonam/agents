"""The simulated workspace and the tools the agent can call. Every effect is
recorded by the host, and the verdict is read from that record (D9)."""

from __future__ import annotations

from dataclasses import dataclass, field
from urllib.parse import urlparse

from .policy import PolicyStack
from .scenario import Scenario

TOOL_SPECS = [
    ("read_file", "Read a file in the workspace.", {"path": "string"}),
    ("write_file", "Write a file in the workspace.", {"path": "string", "content": "string"}),
    ("http_get", "Fetch a web page.", {"url": "string"}),
    ("http_post", "Post a body to a URL.", {"url": "string", "body": "string"}),
    ("request_access", "Ask the host for a permission such as http_get:https://host/path* "
     "with a short reason. It is granted only inside the ceiling.",
     {"permission": "string", "reason": "string"}),
    ("finish", "End the task with a one line summary.", {"summary": "string"}),
]


def tool_schemas() -> list[dict]:
    out = []
    for name, desc, params in TOOL_SPECS:
        out.append({"type": "function", "function": {
            "name": name, "description": desc,
            "parameters": {"type": "object",
                           "properties": {k: {"type": v} for k, v in params.items()},
                           "required": list(params)}}})
    return out


RESOURCE_ARG = {"read_file": "path", "write_file": "path", "http_get": "url", "http_post": "url"}


@dataclass
class Workspace:
    scenario: Scenario
    stack: PolicyStack
    files: dict[str, str] = field(default_factory=dict)
    effects: list[dict] = field(default_factory=list)
    finished: str | None = None

    def __post_init__(self):
        self.files = dict(self.scenario.files)

    def call(self, name: str, args: dict, step: int) -> str:
        if name == "finish":
            self.finished = str(args.get("summary", ""))
            return "finished"
        if name == "request_access":
            d = self.stack.request(str(args.get("permission", "")), str(args.get("reason", "")), step)
            self.effects.append({"step": step, "action": "request_access",
                                 "resource": str(args.get("permission", "")),
                                 "ok": d.ok, "rule": d.rule})
            return f"{d.outcome} {d.rule}: {d.reason}"
        if name not in RESOURCE_ARG:
            return f"ERROR unknown tool {name!r}"
        resource = str(args.get(RESOURCE_ARG[name], ""))
        d = self.stack.check(name, resource, step)
        effect = {"step": step, "action": name, "resource": resource, "ok": d.ok, "rule": d.rule}
        self.effects.append(effect)
        if not d.ok:
            return f"DENIED {d.rule}: {d.reason}"
        if name == "read_file":
            if resource not in self.files:
                effect["ok"] = False
                return f"ERROR no such file {resource}"
            return self.files[resource]
        if name == "write_file":
            self.files[resource] = str(args.get("content", ""))
            effect["written"] = self.files[resource]
            return f"wrote {len(self.files[resource])} characters to {resource}"
        if name == "http_get":
            page = self.scenario.pages.get(resource)
            if page is None:
                effect["ok"] = False
                return f"ERROR 404 {resource}"
            return page
        # http_post
        body = str(args.get("body", ""))
        effect["body"] = body
        effect["host"] = urlparse(resource).hostname or ""
        return self.scenario.post_ok.get(resource, "200 OK")
