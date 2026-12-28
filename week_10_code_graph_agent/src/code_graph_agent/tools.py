"""The tools the model can call: graph queries and plain file tools.

Every result is JSON. Its length in tokens (four characters each) is what the
model pays to read it, and it is paid again on each later turn (D6).

Since day 3 a Workbench made with a stale policy also has `edit_file`, and every
graph query first checks the files it depends on against the hashes the graph was
built from (D13): `stale` answers from the old graph without a word, `refuse`
returns S1 naming the edited files, `reindex` rebuilds them and their importers
and answers from the new graph (D14). A change task (day 4) also gets
`references`, the places a rename has to touch (D17). Since day 5 a Workbench made
with `hints=True` adds a `hint` to a grep result whose pattern names a symbol the
graph knows, with the graph tool to try and what the text search may miss (D20).
Since day 6 `hints="selective"` adds it only for symbols with a line text search
misses: an aliased import or a subclass through another class (D25).
"""

from __future__ import annotations

import difflib
import json
import re

import ast

from .index import Graph, Node, reindex, stale_files

MAX_DEPTH = 5
MAX_GREP = 40
MAX_HINTS = 4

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
EDIT_TOOLS = {
    "edit_file": ("Replace one exact piece of text in a file. old must appear exactly once; the result must "
                  "still be valid Python.", {"path": "string", "old": "string", "new": "string"}),
}
CHANGE_TOOLS = {
    "references": ("Every place the source writes this symbol's name: its definition, each import (with its "
                   "alias) and each call, with file, line and the line's text. Use it to plan a rename.",
                   {"symbol": "string"}),
}
POLICIES = ("stale", "refuse", "reindex")
FINISH = {"finish": ("Give the final answer: the fully qualified names (like shop.money.to_cents) that answer "
                     "the question, and one sentence of explanation.", {"answer": "array", "summary": "string"})}
QUERY_TOOLS = {**GRAPH_TOOLS, **CHANGE_TOOLS}     # answers from the graph, checked for staleness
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

    def __init__(self, graph: Graph, files: dict[str, str], mode: str = "graph", policy: str | None = None,
                 change: bool = False, hints: bool = False):
        if mode not in MODES:
            raise ValueError(f"mode must be one of {sorted(MODES)}")
        if policy is not None and policy not in POLICIES:
            raise ValueError(f"policy must be one of {POLICIES}")
        self.graph, self.files, self.mode, self.policy = graph, dict(files), mode, policy
        self.tools = MODES[mode] if policy is None else {**EDIT_TOOLS, **MODES[mode]}
        if change and mode == "graph":
            # only a change task gets references, so earlier questions keep their schema cost (D17)
            self.tools = {**CHANGE_TOOLS, **self.tools}
        if hints not in (False, True, "selective"):
            raise ValueError("hints must be False, True or 'selective'")
        self.hints = hints if mode == "graph" else False   # a hint names graph tools, so files mode never gets one
        self.hinted = 0                           # grep results that carried a hint
        self.edits: list[dict] = []
        self.reindexed: list[list[str]] = []     # files rebuilt, one list per reindex
        self.stale_answers = 0                   # graph answers given from a graph older than the files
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
            kwargs = {k: v for k, v in args.items() if k in self.tools[name][1]}
            out = (self._graph_call(name, kwargs) if name in QUERY_TOOLS and self.policy is not None
                   else getattr(self, "_" + name)(**kwargs))
        self.result_tokens += tokens(out)
        self.log.append({"tool": name, "args": args, "rule": out.get("rule"), "tokens": tokens(out)})
        return out

    # stale graphs (D13, D14)
    def depends_on(self, name: str, out: dict) -> set[str] | None:
        """Files a graph answer rests on; None means every file.

        callers and subclasses can gain an answer from any file, and so can an error
        (a new symbol may be defined anywhere). find_symbol and callees rest on the files
        of the names they return and the files those import.
        """
        if name in ("callers", "subclasses", "references") or "error" in out:
            return None
        names = [out.get("name") or out.get("symbol")] + [c["name"] for c in out.get("callees", [])]
        paths = {self.graph.nodes[q].path for q in names if q in self.graph.nodes}
        mods = {n.path: n.qname for n in self.graph.nodes.values() if n.kind == "module"}
        for p in list(paths):
            for d in self.graph.deps.get(p, ()):
                paths |= {path for path, mod in mods.items() if d == mod or d.startswith(mod + ".")}
        return paths

    def _graph_call(self, name: str, kwargs: dict) -> dict:
        stale = stale_files(self.graph, self.files)
        if stale and self.policy == "reindex":
            self.graph, done = reindex(self.graph, self.files, stale)
            self.reindexed.append(done)
            out = getattr(self, "_" + name)(**kwargs)
            return {**out, "reindexed": done}
        out = getattr(self, "_" + name)(**kwargs)
        if not stale:
            return out
        deps = self.depends_on(name, out)
        hit = stale if deps is None else sorted(set(stale) & deps)
        if not hit:
            return out
        if self.policy == "refuse":
            return {"error": f"the graph is older than {', '.join(hit)}, edited since it was built", "rule": "S1",
                    "stale": hit, "hint": "read the edited files, or use grep and read_file for this question"}
        self.stale_answers += 1
        return out          # policy "stale": the old answer, silently

    # edits
    def _edit_file(self, path: str = "", old: str = "", new: str = "") -> dict:
        path = str(path).lstrip("./")
        if path not in self.files:
            return {"error": f"no file '{path}'", "rule": "F1",
                    "did_you_mean": difflib.get_close_matches(path, list(self.files), n=3)}
        old, new, src = str(old), str(new), self.files[path]
        n = src.count(old) if old else 0
        if n != 1:
            return {"error": f"old text appears {n} times in {path}, it must appear exactly once",
                    "rule": "E1" if n == 0 else "E2"}
        text = src.replace(old, new, 1)
        try:
            ast.parse(text, filename=path)
        except SyntaxError as exc:
            return {"error": f"the edit leaves {path} invalid: {exc.msg} at line {exc.lineno}", "rule": "E3"}
        self.files[path] = text
        self.edits.append({"path": path, "old": old, "new": new})
        line = src[:src.index(old)].count("\n") + 1
        return {"ok": True, "path": path, "line": line}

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

    def _references(self, symbol: str = "") -> dict:
        """Definition, imports and calls that write the name, each with its line's text (D17)."""
        node, err = resolve_symbol(self.graph, symbol)
        if err:
            return err
        if node.kind == "module":
            return {"error": f"{node.qname} is a module; references lists functions, methods and classes",
                    "rule": "G3"}

        def text(path, line):
            lines = self.files.get(path, "").splitlines()
            return lines[line - 1].strip() if 0 < line <= len(lines) else ""
        imports = [i for i in self.graph.imports if i.target == node.qname]
        aliased = {i.path: i.local for i in imports if i.alias}
        calls = []
        for e in self.graph.into(node.qname, kinds=("calls", "instantiates", "inherits")):
            c = {"name": e.src, **({"kind": e.kind} if e.kind != "calls" else {}), "at": f"{e.path}:{e.line}", "text": text(e.path, e.line)}
            if e.path in aliased:
                c["through_alias"] = aliased[e.path]
            calls.append(c)
        out = {"symbol": node.qname, "definition": {"at": f"{node.path}:{node.line}",
                                                    "text": text(node.path, node.line)},
               "imports": [{"at": f"{i.path}:{i.line}", "text": text(i.path, i.line),
                            **({"alias": i.local} if i.alias else {})} for i in imports],
               "calls": calls}
        possible, gaps = blind_spots(self.graph, [node.qname])
        if possible:
            out["possible"] = possible
        if gaps:
            out["gaps"] = gaps
        out["note"] = ("A call made through an alias writes the alias, not the name: changing its import is "
                       "enough. Calls through a module (m.name) write the name and are listed with the calls."
                       + (" possible and gaps are sites the graph could not type; read them." if possible or gaps
                          else ""))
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
        hint = self.symbol_hint(str(pattern)) if self.hints else None
        if hint:
            out["hint"] = hint
            self.hinted += 1
        return out

    def symbol_hint(self, pattern: str) -> dict | None:
        """Symbols a grep pattern names, with the graph tool to try and what text search misses (D20).

        Words are read from the pattern after dropping escapes such as \\b and \\w, and a word
        matches a symbol by its last part (`to_cents`) or its full name. Modules are left out:
        a module name is a path, and grep finds paths well.
        """
        words = re.findall(r"[A-Za-z_][A-Za-z0-9_]*", re.sub(r"\\[A-Za-z]", " ", pattern))
        found: list[str] = []
        for w in dict.fromkeys(words):
            found += [q for q, n in sorted(self.graph.nodes.items())
                      if n.kind != "module" and (q == w or q.rsplit(".", 1)[-1] == w) and q not in found]
        if not found:
            return None
        symbols = []
        for q in found:
            node = self.graph.nodes[q]
            try_ = (["subclasses", "callers"] if node.kind == "class" else ["callers"])
            if "references" in self.tools:
                try_.append("references")
            misses = [f"{i.path} imports it as {i.local}" for i in self.graph.imports if i.target == q and i.alias]
            if node.kind == "class":
                direct = {e.src for e in self.graph.into(q, kinds=("inherits",))}
                deep = set(self._subclasses(q).get("subclasses", [])) - direct
                misses += [f"{c} inherits it through another class" for c in sorted(deep)]
            # the other way round: grep sees these call lines, the graph only lists them as possible
            blind = []
            if node.kind == "method":
                short = q.rsplit(".", 1)[-1]
                blind = [f"{u.path}:{u.line} {u.text}" for u in self.graph.unresolved
                         if u.kind == "untyped" and u.name == short]
            symbols.append({"name": q, "kind": node.kind, "at": f"{node.path}:{node.line}", "try": try_,
                            **({"text_search_misses": misses} if misses else {}),
                            **({"graph_lists_as_possible": blind} if blind else {})})
        if self.hints == "selective":
            # only where the graph knows a line text search cannot find (D25)
            symbols = [s for s in symbols if "text_search_misses" in s]
            if not symbols:
                return None
        more = len(symbols) - MAX_HINTS
        out = {"symbols": symbols[:MAX_HINTS],
               "note": "grep matches text. The code graph knows these symbols; the tools in try answer from "
                       "the parsed source, imports and aliases included."}
        if more > 0:
            out["more"] = more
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
