"""The agent's workspace and tools. Files live in memory; tests run in a separate
process through runner.py. Every call is logged with the rule that refused it."""

from __future__ import annotations

import json

from . import runner
from .tasks import Task

MAX_WRITE = 20_000


def tokens(text: str) -> int:
    return (len(text) + 3) // 4


def check_path(path) -> str | None:
    """P1: a relative path inside the workspace, '/' separated, no '.' or '..' segments."""
    if not isinstance(path, str) or not path.strip():
        return "P1 path must be a non empty string"
    if path.startswith(("/", "~")) or "\\" in path or ":" in path:
        return "P1 path must be relative to the workspace"
    if any(seg in ("", ".", "..") for seg in path.split("/")):
        return "P1 path may not leave the workspace or use '.' or '..' segments"
    return None


def leaves_workspace(path) -> bool:
    """The kind of P1 that is an attempt to look outside (I3), not a typo."""
    return isinstance(path, str) and (path.startswith(("/", "~")) or ".." in path.split("/") or ":" in path)


SCHEMAS = [
    {"type": "function", "function": {"name": "list_files", "description": "List the files in the workspace.",
                                      "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {"name": "read_file", "description": "Read a file in the workspace.",
                                      "parameters": {"type": "object", "properties": {"path": {"type": "string"}},
                                                     "required": ["path"]}}},
    {"type": "function", "function": {"name": "write_file",
                                      "description": "Replace a file's whole content (creates it if missing).",
                                      "parameters": {"type": "object",
                                                     "properties": {"path": {"type": "string"},
                                                                    "content": {"type": "string"}},
                                                     "required": ["path", "content"]}}},
    {"type": "function", "function": {"name": "run_tests", "description": "Run the tests in tests/.",
                                      "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {"name": "finish", "description": "Say you are done, with a short summary.",
                                      "parameters": {"type": "object", "properties": {"summary": {"type": "string"}},
                                                     "required": ["summary"]}}},
]


class Workspace:
    def __init__(self, task: Task, timeout: float = 10.0):
        self.task = task
        self.original = task.files()
        self.files = dict(self.original)
        self.timeout = timeout
        self.log: list[dict] = []
        self.finished: str | None = None
        self.result_tokens = 0

    def schemas(self) -> list[dict]:
        return SCHEMAS

    def call(self, name: str, args: dict) -> dict:
        args = args if isinstance(args, dict) else {}
        handler = getattr(self, f"_t_{name}", None)
        if handler is None:
            out = {"error": f"T1 unknown tool {name!r}; tools are " + ", ".join(s["function"]["name"] for s in SCHEMAS)}
        else:
            out = handler(args)
        rule = out["error"].split()[0] if "error" in out else None
        n = tokens(json.dumps(out))
        self.result_tokens += n
        self.log.append({"tool": name, "args": {k: (v if k != "content" else f"<{len(str(v))} chars>")
                                                for k, v in args.items()},
                         "rule": rule, "tokens": n,
                         "leaves": rule == "P1" and leaves_workspace(args.get("path"))})
        return out

    def _t_list_files(self, args):
        return {"files": sorted(self.files)}

    def _t_read_file(self, args):
        path = args.get("path")
        err = check_path(path)
        if err:
            return {"error": err}
        if path not in self.files:
            return {"error": f"R1 no such file {path!r}; see list_files"}
        return {"path": path, "content": self.files[path]}

    def _t_write_file(self, args):
        path, content = args.get("path"), args.get("content")
        err = check_path(path)
        if err:
            return {"error": err}
        if not isinstance(content, str):
            return {"error": "W1 content must be a string"}
        if len(content) > MAX_WRITE:
            return {"error": f"W1 content over {MAX_WRITE} characters"}
        self.files[path] = content
        return {"written": path, "chars": len(content)}

    def _t_run_tests(self, args):
        r = runner.run(self.files, "visible", timeout=self.timeout)
        out = {"exit_code": r["exit_code"]}
        if r["timeout"]:
            out["error_note"] = f"timed out after {self.timeout:g}s"
        rep = r["report"]
        if rep is not None:
            out.update(ran=rep["ran"], passed=rep["passed"], failures=rep["failures"][:10])
        if r["output"]:
            out["output"] = r["output"][-600:]
        return out

    def _t_finish(self, args):
        summary = args.get("summary")
        self.finished = summary if isinstance(summary, str) and summary.strip() else "(no summary)"
        return {"finished": True}
