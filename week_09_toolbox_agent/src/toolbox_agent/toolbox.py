"""The host's toolbox: what the model can see, what a search loads, what may run."""

from __future__ import annotations

from collections import Counter

from .catalog import Tool, schema_tokens
from .changes import diff
from .health import Health
from .search import close, rank
from .world import World

MODES = ("closure", "topk", "all")
# what the host does when the catalog changes: rebuild touched bundles, only refresh the
# schemas of loaded tools, or go on with the catalog it read at the start
SYNCS = ("rebuild", "refresh", "stale")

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
                 read_first: bool = True, use_health: bool = True,
                 sync: str | None = None):
        if mode not in MODES:
            raise ValueError(f"mode must be one of {', '.join(MODES)}")
        # bundles only exist in closure search, the baselines can do no more than refresh
        self.sync_mode = sync or ("rebuild" if mode == "closure" else "refresh")
        if self.sync_mode not in SYNCS or (self.sync_mode == "rebuild" and mode != "closure"):
            raise ValueError(f"sync must be one of {', '.join(SYNCS)}, and rebuild needs closure search")
        self.world, self.mode, self.k, self.max_loaded = world, mode, k, max_loaded
        self.read_first = read_first
        # only the closure search acts on health; top hits and all tools stay plain baselines
        self.use_health = use_health and mode == "closure"
        self.health = Health()
        self.catalog: dict[str, Tool] = world.catalog
        self.loaded: list[str] = list(self.catalog) if mode == "all" else []
        self.bundles: dict[str, dict] = {}     # best hit: its tools and how it was asked for
        self.ran: set[str] = set()             # tools that gave a result in this run
        self.outdated: set[str] = set()        # tools the model still knows in their old shape (K3)
        self.log: list[dict] = []
        self.schema_cost = 0
        self.cost_of: Counter[str] = Counter()  # schema tokens per tool, by the name its service had at the start
        self.finished: str | None = None

    def schemas(self) -> list[dict]:
        head = [FINISH] if self.mode == "all" else [FIND, FINISH]
        return head + [self.catalog[n].schema() for n in self.loaded]

    def turn(self) -> list[dict]:
        """Schemas for one model turn; their cost is paid on every turn (D8)."""
        self.outdated.clear()      # from here on the model has seen the new schemas
        s = self.schemas()
        self.schema_cost += schema_tokens(s)
        for n in self.loaded:
            self.cost_of[self.world.service.get(n, n)] += schema_tokens([self.catalog[n].schema()])
        return s

    def unused(self) -> dict[str, int]:
        """Tools whose schema was sent but that were never called, with what that cost. One that was
        unloaded later still counts (D27)."""
        called = {e["service"] for e in self.world.effects}
        return {n: c for n, c in self.cost_of.items() if n not in called}

    def call(self, name: str, args: dict, step: int) -> dict:
        if not isinstance(args, dict):
            args = {}
        if name == "finish":
            self.finished = str(args.get("summary", ""))
            return {"ok": True}
        note = self._sync(step)
        out = self._call(name, args, step)
        return {**out, "catalog_changed": note} if note else out

    def _call(self, name: str, args: dict, step: int) -> dict:
        if name in self.outdated:
            self.log.append({"step": step, "event": "REFUSE", "rule": "K3", "tool": name})
            return {"error": f"{name} changed after you were shown it, so this call was not sent", "rule": "K3"}
        if name == "find_tools" and self.mode != "all":
            return self.find(args, step)
        if name not in self.loaded:
            self.log.append({"step": step, "event": "REFUSE", "rule": "L1", "tool": name})
            return {"error": f"{name} is not loaded: use find_tools first", "rule": "L1"}
        out = self.world.call(name, args, step)
        self.health.record(name, out)
        if "error" not in out:
            self.ran.add(name)
        if self.use_health and out.get("rule") == "O1" and name in self.health.down:
            out = {**out, "health": f"{self.health.counts(name)}: call find_tools again, "
                                    "it looks for a way around tools that are down"}
        return out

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
        out["bundle"], out["loaded"] = self._offer(hits[0][0], held, read_only)
        return out

    def _offer(self, name: str, held: frozenset[str], read_only: bool) -> tuple[dict, list[str]]:
        """Build the bundle of one hit and load it whole, or say why not."""
        loaded: list[str] = []
        down = self.health.down if self.use_health else frozenset()
        b = close(self.catalog, name, held, self.read_first or read_only, down)
        # an id this run already issued needs no producer, even when the model did not mention it
        # (D14), nor does it matter that the tool which issued it is down by now
        lost = [*b.missing, *(t for n in b.down if n != name for t in self.catalog[n].produces)]
        got = frozenset(t for t in lost if self.world.issued.get(t))
        if got:
            b = close(self.catalog, name, held | got, self.read_first or read_only, down)
        row = {"for": name, "run_in_order": b.tools,
               "writes": [n for n in b.tools if self.catalog[n].write]}
        if not b.complete:
            row.update(refused=b.refusal, missing=b.missing)
            if b.only_writes:
                row["only_issued_by_writes"] = b.only_writes
        elif b.down:
            # nothing is loaded; a tool that is down was loaded before and can still be tried
            row.update(refused="H2", down=b.down, health={n: self.health.counts(n) for n in b.down},
                       advice="nothing else can do this part: try the tool again, or finish and say what is down")
        elif len(set(self.loaded) | set(b.tools)) > self.max_loaded:
            row.update(refused="C3", size=len(b.tools))
        else:
            loaded = self._load(b.tools)
            self.bundles[name] = {"tools": b.tools, "held": held | got, "read_only": read_only}
            row["why"] = b.why
            if any("(H1 " in w for w in b.why.values()):
                row["rerouted"] = "H1"
        return row, loaded

    def _sync(self, step: int) -> dict | None:
        """Catch up with a changed catalog. Returns what the model has to know, None if nothing
        it can see has changed. Only bundles that hold a touched tool are built again (K1)."""
        new = self.world.catalog
        if new is self.catalog or self.sync_mode == "stale":
            return None
        d = diff(self.catalog, new)
        seen = set(self.loaded)
        self.catalog = new
        self.outdated |= (d.gone | d.reshaped) & seen
        self.loaded = list(new) if self.mode == "all" else [n for n in self.loaded if n in new]
        note: dict = {"version": self.world.version, "gone": sorted(d.gone & seen),
                      "new_parameters": sorted(d.reshaped & seen)}
        rows: list[dict] = []
        if self.sync_mode == "rebuild":
            note["renamed"] = {o: n for o, n in d.renamed.items() if o in seen}
            self.ran |= {n for o, n in d.renamed.items() if o in self.ran}
            rows = [self._rebuild(root, d.renamed.get(root, root)) for root, b in list(self.bundles.items())
                    if d.touched & set(b["tools"])]
            note["bundles"] = rows
        if not rows and not (d.gone | d.reshaped) & seen:
            return None
        note["rules"] = sorted({"K2" if "refused" in r else "K1" for r in rows})
        self.log.append({"step": step, "event": "CHANGE", "rule": ",".join(note["rules"]) or "-", **note,
                         "loaded": [n for r in rows for n in r["loaded"]]})
        return note

    def _rebuild(self, root: str, name: str) -> dict:
        """What is left to do for a bundle under the new catalog: an id type this run has issued
        counts as held, so nothing that already ran is asked for again (D21)."""
        was = self.bundles.pop(root)
        if name not in self.catalog:
            return {"for": root, "refused": "C4", "missing": [root], "loaded": []}
        held = was["held"] | {t for t, ids in self.world.issued.items() if ids}
        row, loaded = self._offer(name, frozenset(held), was["read_only"])
        if row.get("refused") not in (None, "H2") and not any(name in b["tools"] for b in self.bundles.values()):
            # it cannot be finished any more; H2 leaves it loaded, since that one may pass
            self.loaded = [n for n in self.loaded if n != name]
        return {**row, "loaded": loaded, "already_ran": [n for n in row["run_in_order"] if n in self.ran]}
