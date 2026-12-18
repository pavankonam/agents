"""Tool search. `rank` is plain BM25 over names and descriptions; `close` turns a
hit into a bundle that holds everything needed to run it and to prove it ran."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field

from .catalog import Tool

STOP = frozenset("a an and at by for from in into is it of on one or that the this to with".split())


def words(text: str) -> list[str]:
    out = []
    for w in re.findall(r"[a-z0-9]+", text.lower()):
        if w in STOP:
            continue
        out.append(w[:-1] if len(w) > 3 and w.endswith("s") and not w.endswith("ss") else w)
    return out


def rank(catalog: dict[str, Tool], query: str, k: int = 3, read_only: bool = False) -> list[tuple[str, float]]:
    """Top k tools with a score above zero. Ties break by name, so it is deterministic.
    `read_only` leaves writes out of the hits; scores stay those of the full catalog."""
    docs = {n: words(n.replace("_", " ") + " " + t.description) for n, t in catalog.items()}
    if not docs:
        return []
    avg = sum(map(len, docs.values())) / len(docs)
    terms = set(words(query))
    df = {q: sum(q in d for d in docs.values()) for q in terms}
    scored = []
    for name, doc in docs.items():
        if read_only and catalog[name].write:
            continue
        s = 0.0
        for q in terms:
            tf = doc.count(q)
            if tf:
                idf = math.log(1 + (len(docs) - df[q] + 0.5) / (df[q] + 0.5))
                s += idf * tf * 2.2 / (tf + 1.2 * (0.25 + 0.75 * len(doc) / avg))
        if s > 0:
            scored.append((name, round(s, 4)))
    return sorted(scored, key=lambda x: (-x[1], x[0]))[:k]


@dataclass
class Bundle:
    root: str
    tools: list[str] = field(default_factory=list)   # in an order that can be run
    why: dict[str, str] = field(default_factory=dict)
    missing: list[str] = field(default_factory=list)  # types the bundle cannot get, or a confirming read that is gone
    only_writes: dict[str, list[str]] = field(default_factory=dict)  # missing type: writes that issue it (C7)
    down: list[str] = field(default_factory=list)     # tools in the bundle that are down (H2)

    @property
    def complete(self) -> bool:
        return not self.missing

    @property
    def refusal(self) -> str | None:
        """C4 if some type has no producer at all, C7 if a write would be the only way,
        H2 if the bundle is whole but holds a tool that is down."""
        if self.complete:
            return "H2" if self.down else None
        return "C7" if all(t in self.only_writes for t in self.missing) else "C4"


def _plan(catalog, name, have, path, writes, read_first, down=frozenset()) -> tuple[list[str], dict[str, str], list[str]]:
    """Producers first, then the tool itself. `path` stops cycles. `writes` says whether a
    write may produce; `read_first` prefers the plan with fewer writes. Tools that are `down`
    count after writes: a write never stands in for a lookup that is down (D17)."""
    order: list[str] = []
    why: dict[str, str] = {}
    missing: list[str] = []
    for need in catalog[name].needs:
        if need in have or any(need in catalog[t].produces for t in order):
            continue
        options = []
        for p in sorted(catalog):
            if need in catalog[p].produces and p != name and p not in path and (writes or not catalog[p].write):
                sub = _plan(catalog, p, have, path | {name}, writes, read_first, down)
                changes = sum(catalog[t].write for t in sub[0]) if read_first else 0
                options.append((len(sub[2]), changes, sum(t in down for t in sub[0]), len(sub[0]), p, sub))
        if not options:
            missing.append(need)
            continue
        *_, producer, (o, w, m) = min(options, key=lambda x: x[:5])
        usual = min(options, key=lambda x: x[:2] + x[3:5])[4]
        note = f" (H1 {usual} is not usable now)" if usual != producer else ""
        for t in o:
            if t not in order:
                order.append(t)
                why[t] = w.get(t) or f"C1 produces {need} for {name}{note}"
        missing += [x for x in m if x not in missing]
    order.append(name)
    return order, why, missing


def close(catalog: dict[str, Tool], root: str, have: frozenset[str] = frozenset(),
          read_first: bool = True, down: frozenset[str] = frozenset()) -> Bundle:
    """C1 producers of every needed id type, recursively; C2 the read that confirms
    the root write; C4 types with no producer are reported, never hidden; C7 a write
    produces only for a root that is a write, and only when no lookup can.
    H1 a producer that is down gives way to one that works; H2 if none does, the bundle
    is marked with the tools that are down. `read_first=False` gives the day 1 rules, kept as a baseline (D13)."""
    order, why, missing = _plan(catalog, root, have, frozenset(),
                                catalog[root].write or not read_first, read_first, down)
    why[root] = "hit"
    confirm = catalog[root].confirm
    if confirm and confirm not in catalog:
        missing.append(confirm)        # nothing can prove the write landed any more: C4 too (D22)
    elif confirm and confirm not in order:
        # what the plan already yields does not have to be produced again
        got = have | {t for n in order for t in catalog[n].produces}
        o, w, m = _plan(catalog, confirm, got, frozenset(), not read_first, read_first, down)
        for t in o:
            if t not in order:
                order.append(t)
                why[t] = w.get(t) or f"C2 confirms {root}"
        missing += [x for x in m if x not in missing]
    writers = {t: sorted(n for n in catalog if catalog[n].write and n != root and t in catalog[n].produces)
               for t in missing}
    return Bundle(root, order, why, missing, {t: w for t, w in writers.items() if w},
                  [t for t in order if t in down])
