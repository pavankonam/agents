"""The host's toolbox: what the model can see, what a search loads, what may run."""

from __future__ import annotations

from .catalog import Tool, schema_tokens
from .search import close, rank
from .world import World

MODES = ("closure", "topk", "all")

FIND = {"type": "function", "function": {
    "name": "find_tools",
    "description": "Search the tool catalog by what you want to do. The tools it loads can be called next.",
    "parameters": {"type": "object", "required": ["query"], "properties": {
        "query": {"type": "string", "description": "the action you need, in a few words"},
        "have": {"type": "array", "items": {"type": "string"},
                 "description": "id types you already hold from tool results, for example customer_id"},
        "read_only": {"type": "boolean",
                      "description": "true when you only want to look something up: no tool that changes "
                                     "anything is loaded"}}}}}
FINISH = {"type": "function", "function": {
    "name": "finish", "description": "End the task with a short summary.",
    "parameters": {"type": "object", "required": ["summary"],
                   "properties": {"summary": {"type": "string"}}}}}


class Toolbox:
    def __init__(self, world: World, *, mode: str = "closure", k: int = 3, max_loaded: int = 12,
                 read_first: bool = True):
        if mode not in MODES:
            raise ValueError(f"mode must be one of {', '.join(MODES)}")
        self.world, self.mode, self.k, self.max_loaded = world, mode, k, max_loaded
        self.read_first = read_first
        self.catalog: dict[str, Tool] = world.catalog
        self.loaded: list[str] = list(self.catalog) if mode == "all" else []
        self.log: list[dict] = []
        self.schema_cost = 0
        self.finished: str | None = None

    def schemas(self) -> list[dict]:
        head = [FINISH] if self.mode == "all" else [FIND, FINISH]
        return head + [self.catalog[n].schema() for n in self.loaded]

    def turn(self) -> list[dict]:
        """Schemas for one model turn; their cost is paid on every turn (D8)."""
        s = self.schemas()
        self.schema_cost += schema_tokens(s)
        return s

    def call(self, name: str, args: dict, step: int) -> dict:
        if not isinstance(args, dict):
            args = {}
        if name == "finish":
            self.finished = str(args.get("summary", ""))
            return {"ok": True}
        if name == "find_tools" and self.mode != "all":
            return self.find(args, step)
        if name not in self.loaded:
            self.log.append({"step": step, "event": "REFUSE", "rule": "L1", "tool": name})
            return {"error": f"{name} is not loaded: use find_tools first", "rule": "L1"}
        return self.world.call(name, args, step)

    def find(self, args: dict, step: int) -> dict:
        query = str(args.get("query") or "")
        # small models send "true" as text; anything that is not a clear no counts as yes
        read_only = str(args.get("read_only") or "false").strip().lower() not in ("false", "no", "0")
        hits = rank(self.catalog, query, self.k, read_only)
        if not hits:
            self.log.append({"step": step, "event": "SEARCH", "rule": "R1", "query": query, "loaded": []})
            return {"error": "no tool matches: describe the action in other words", "rule": "R1"}
        out = self._topk(hits) if self.mode == "topk" else self._closure(hits, args.get("have"), read_only)
        self.log.append({"step": step, "event": "SEARCH", "query": query, "read_only": read_only,
                         "hits": [h for h, _ in hits], **out})
        return out

    def _load(self, names: list[str]) -> list[str]:
        new = [n for n in names if n not in self.loaded]
        self.loaded += new
        return new

    def _topk(self, hits) -> dict:
        names = [n for n, _ in hits]
        room = self.max_loaded - len(self.loaded)
        return {"loaded": self._load([n for n in names if n not in self.loaded][:room])}

    def _closure(self, hits, have, read_only) -> dict:
        claimed = have if isinstance(have, list) else []
        # C5: an id type counts as held only if a tool really issued one
        held = frozenset(t for t in claimed if isinstance(t, str) and self.world.issued.get(t))
        out: dict = {"loaded": []}
        ignored = [t for t in claimed if t not in held]
        if ignored:
            out["ignored_have"] = {"types": ignored, "rule": "C5"}
        # C6: only the best hit is loaded; the others are named and can be searched for
        out["also_found"] = [n for n, _ in hits[1:]]
        name = hits[0][0]
        b = close(self.catalog, name, held, self.read_first or read_only)
        # an id this run already issued needs no producer, even when the model did not mention it
        got = frozenset(t for t in b.missing if self.world.issued.get(t))
        if got:
            b = close(self.catalog, name, held | got, self.read_first or read_only)
        row = {"for": name, "run_in_order": b.tools,
               "writes": [n for n in b.tools if self.catalog[n].write]}
        if not b.complete:
            row.update(refused=b.refusal, missing=b.missing)
            if b.only_writes:
                row["only_issued_by_writes"] = b.only_writes
        elif len(set(self.loaded) | set(b.tools)) > self.max_loaded:
            row.update(refused="C3", size=len(b.tools))
        else:
            out["loaded"] = self._load(b.tools)
            row["why"] = b.why
        out["bundle"] = row
        return out
