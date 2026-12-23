"""The tools the model can call: graph queries and plain file tools.

Every result is JSON. Its length in tokens (four characters each) is what the
model pays to read it, and it is paid again on each later turn (D6).
"""

from __future__ import annotations

import difflib
import json
import re

from .index import Graph, Node

MAX_DEPTH = 5
MAX_GREP = 40

GRAPH_TOOLS = {
    "find_symbol": ("Find where a function, method, class or module is defined. Accepts a full or partial "
                    "dotted name such as 'Order.total'.", {"name": "string"}),
    "callers": ("Functions that call this symbol (or create this class), with file and line. depth 2 or more "
                "also follows their callers. 'possible' and 'gaps' are calls the graph could not type: read "
                "those sites before you count them.", {"symbol": "string", "depth": "integer"}),
    "callees": ("Functions and classes this symbol calls, with file and line. depth 2 or more follows them too.",
                {"symbol": "string", "depth": "integer"}),
    "subclasses": ("Classes that inherit from this class, directly or through other classes.", {"symbol": "string"}),
}
FILE_TOOLS = {
    "list_files": ("List every file in the repository.", {}),
    "grep": ("Search all files with a Python regular expression. Returns path:line: text, at most 40 lines.",
             {"pattern": "string"}),
    "read_file": ("Read one file with line numbers.", {"path": "string"}),
}
FINISH = {"finish": ("Give the final answer: the fully qualified names (like shop.money.to_cents) that answer "
                     "the question, and one sentence of explanation.", {"answer": "array", "summary": "string"})}
MODES = {"graph": {**GRAPH_TOOLS, **FILE_TOOLS, **FINISH}, "files": {**FILE_TOOLS, **FINISH}}


def schema(name: str, spec) -> dict:
    desc, params = spec
    props = {k: ({"type": "array", "items": {"type": "string"}} if t == "array" else {"type": t})
             for k, t in params.items()}
    required = [k for k in params if k != "depth"]
    return {"type": "function", "function": {"name": name, "description": desc,
                                             "parameters": {"type": "object", "properties": props,
                                                            "required": required}}}


def tokens(obj) -> int:
    return len(obj if isinstance(obj, str) else json.dumps(obj)) // 4


def resolve_symbol(g: Graph, name: str) -> tuple[Node | None, dict | None]:
    """Exact name, or a unique match on a dotted suffix. G1 unknown, G2 ambiguous."""
    name = str(name or "").strip().rstrip("()")
    if name in g.nodes:
        return g.nodes[name], None
    hits = sorted(q for q in g.nodes if q.endswith("." + name))
    if len(hits) == 1:
        return g.nodes[hits[0]], None
    if hits:
        return None, {"error": f"'{name}' matches {len(hits)} symbols, use one of them", "rule": "G2",
                      "candidates": hits}
    close = difflib.get_close_matches(name, list(g.nodes), n=3, cutoff=0.5)
    short = difflib.get_close_matches(name, sorted({q.rsplit(".", 1)[-1] for q in g.nodes}), n=3, cutoff=0.6)
    close += [q for q in sorted(g.nodes) if q.rsplit(".", 1)[-1] in short and q not in close][:3]
    return None, {"error": f"no symbol named '{name}'", "rule": "G1", "did_you_mean": close[:5]}


def _depth(value) -> int:
    try:
        return max(1, min(MAX_DEPTH, int(value)))
    except (TypeError, ValueError):
        return 1


def _walk(g: Graph, start: str, depth: int, forward: bool) -> list[dict]:
    seen, out, frontier = {start}, [], [start]
    for d in range(1, depth + 1):
        nxt = []
        for q in frontier:
            for e in (g.out(q) if forward else g.into(q)):
                other = e.dst if forward else e.src
                if other in seen:
                    continue
                seen.add(other)
                nxt.append(other)
                out.append({"name": other, "kind": e.kind, "via": q, "at": f"{e.path}:{e.line}", "depth": d})
        frontier = nxt
    return out


def blind_spots(g: Graph, qnames: list[str]) -> tuple[list[dict], list[dict]]:
    """Sites that may call these symbols but are not edges (D10).

    possible: an untyped receiver calls a method with the same name. gaps: a dynamic
    call (getattr, a handler table) whose targets include the symbol or are unknown.
    """
    possible, gaps = [], []
    for q in qnames:
        node = g.nodes[q]
        short = q.rsplit(".", 1)[-1]
        if node.kind == "method":
            same = sorted(x for x, n in g.nodes.items() if n.kind == "method" and x.rsplit(".", 1)[-1] == short)
            names = (f"the only method named {short} is {same[0]}" if len(same) == 1
                     else f"{len(same)} methods are named {short}: {', '.join(same)}")
            for u in g.unresolved:
                if u.kind == "untyped" and u.name == short:
                    possible.append({"name": u.src, "for": q, "call": u.text, "at": f"{u.path}:{u.line}",
                                     "reason": f"{u.reason}; {names}"})
        if node.kind in ("function", "method"):
            for u in g.unresolved:
                if u.kind == "dynamic" and (u.targets is None or q in u.targets):
                    gaps.append({"name": u.src, "for": q, "call": u.text, "at": f"{u.path}:{u.line}",
                                 "reason": u.reason})
    return possible, gaps


class Workbench:
    """Runs tool calls for one mode and keeps the log and costs."""

    def __init__(self, graph: Graph, files: dict[str, str], mode: str = "graph"):
        if mode not in MODES:
            raise ValueError(f"mode must be one of {sorted(MODES)}")
        self.graph, self.files, self.mode = graph, files, mode
        self.tools = MODES[mode]
        self.log: list[dict] = []
        self.finished: dict | None = None
        self.result_tokens = 0

    def schemas(self) -> list[dict]:
        return [schema(n, s) for n, s in self.tools.items()]

    def schema_tokens(self) -> int:
        return tokens(self.schemas())

    def call(self, name: str, args: dict) -> dict:
        args = args if isinstance(args, dict) else {}
        if name not in self.tools:
            out = {"error": f"tool '{name}' is not available in {self.mode} mode", "rule": "T1",
                   "available": sorted(self.tools)}
        else:
            out = getattr(self, "_" + name)(**{k: v for k, v in args.items() if k in self.tools[name][1]})
        self.result_tokens += tokens(out)
        self.log.append({"tool": name, "args": args, "rule": out.get("rule"), "tokens": tokens(out)})
        return out

    # graph tools
    def _find_symbol(self, name: str = "") -> dict:
        node, err = resolve_symbol(self.graph, name)
        if err:
            return err
        return {"name": node.qname, "kind": node.kind, "at": f"{node.path}:{node.line}"}

    def _callers(self, symbol: str = "", depth=1) -> dict:
        node, err = resolve_symbol(self.graph, symbol)
        if err:
            return err
        d = _depth(depth)
        walked = _walk(self.graph, node.qname, d, forward=False)
        out = {"symbol": node.qname, "callers": walked}
        # blind spots of the symbol and of each level whose callers were followed, never of the last level
        possible, gaps = blind_spots(self.graph, [node.qname] + [c["name"] for c in walked if c["depth"] < d])
        if possible:
            out["possible"] = possible
        if gaps:
            out["gaps"] = gaps
        if possible or gaps:
            out["note"] = ("possible and gaps are not edges: the graph could not type the receiver or the call "
                           "is chosen at run time. Read each site before you count it.")
        return out

    def _callees(self, symbol: str = "", depth=1) -> dict:
        node, err = resolve_symbol(self.graph, symbol)
        if err:
            return err
        out = {"symbol": node.qname, "callees": _walk(self.graph, node.qname, _depth(depth), forward=True)}
        mine = [{"call": u.text, "kind": u.kind, "at": f"{u.path}:{u.line}", "reason": u.reason,
                 **({"may_reach": list(u.targets)} if u.targets else {})}
                for u in self.graph.unresolved if u.src == node.qname]
        if mine:
            out["unresolved"] = mine
        return out

    def _subclasses(self, symbol: str = "") -> dict:
        node, err = resolve_symbol(self.graph, symbol)
        if err:
            return err
        if node.kind != "class":
            return {"error": f"{node.qname} is a {node.kind}, not a class", "rule": "G3"}
        found, frontier = [], [node.qname]
        while frontier:
            nxt = []
            for q in frontier:
                for e in self.graph.into(q, kinds=("inherits",)):
                    if e.src not in found:
                        found.append(e.src)
                        nxt.append(e.src)
            frontier = nxt
        return {"symbol": node.qname, "subclasses": found}

    # file tools
    def _list_files(self) -> dict:
        return {"files": list(self.files)}

    def _grep(self, pattern: str = "") -> dict:
        try:
            rx = re.compile(str(pattern))
        except re.error as exc:
            return {"error": f"bad regular expression: {exc}", "rule": "F2"}
        lines = [f"{p}:{i}: {line.strip()}" for p, src in self.files.items()
                 for i, line in enumerate(src.splitlines(), 1) if rx.search(line)]
        out = {"matches": lines[:MAX_GREP]}
        if len(lines) > MAX_GREP:
            out["truncated"] = len(lines) - MAX_GREP
        return out

    def _read_file(self, path: str = "") -> dict:
        path = str(path).lstrip("./")
        if path not in self.files:
            return {"error": f"no file '{path}'", "rule": "F1",
                    "did_you_mean": difflib.get_close_matches(path, list(self.files), n=3)}
        return {"path": path, "text": "\n".join(f"{i:>3} {l}" for i, l in
                                               enumerate(self.files[path].splitlines(), 1))}

    def _finish(self, answer=None, summary: str = "") -> dict:
        if isinstance(answer, str):
            answer = [a.strip() for a in re.split(r"[,\n]", answer) if a.strip()]
        self.finished = {"answer": [str(a) for a in (answer or [])], "summary": str(summary or "")}
        return {"ok": True}
