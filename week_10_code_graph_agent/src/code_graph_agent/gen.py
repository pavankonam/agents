"""Seeded repositories, so the graph and the files can be compared over many shapes (day 6).

`generate(seed, shape)` writes a small package `app/` that runs and returns, with it,
the answers the generator planned: which functions call the leaf function directly,
which reach it through other functions, and which call the method of the one class.
Those answers come from the plan, not from the index, so a test can check the graph
against them (D23). A shape sets four things:

* modules: how many modules the package has (each also gets two functions that call nothing)
* alias_rate: the share of imports between modules written `from .mX import f as g`
* depth: how many levels of callers sit above the leaf (3 at level 1, 2 at each level above)
* untyped_share: the share of the 4 method callers whose receiver has no annotation

Imports only point at modules with a lower number, so the package never has an import
cycle and every function can be called. The question for each kind is worded by the
seed from three templates written as a person would ask (D24).
"""

from __future__ import annotations

import random
from dataclasses import asdict, dataclass

from .scenario import Scenario

VERBS = ["parse", "load", "scale", "merge", "round", "check", "build", "split", "count", "shift",
         "apply", "trim", "fold", "pack", "sort", "rank", "mark", "send", "fetch", "clamp"]
NOUNS = ["rate", "batch", "token", "entry", "price", "slot", "queue", "frame", "total", "score",
         "block", "range", "level", "label", "share", "chunk", "point", "limit", "delta", "index"]
CLASSES = ["Ledger", "Basket", "Router", "Tally", "Archive", "Mailbox", "Planner", "Gauge"]
METHOD_CALLERS = 4

TEMPLATES = {
    "direct": ("Which functions or methods in this repository call {t} directly?",
               "Name every function whose own body calls {t}.",
               "Who calls {t} directly? Give fully qualified names."),
    "impact": ("If {t} changes, which functions could be affected? List every function that calls it, "
               "directly or through other functions.",
               "Which functions depend on {t}, directly or indirectly through calls?",
               "List every function that would break if {t} were removed, counting callers of its callers."),
    "method": ("Which functions or methods in this repository call {t} directly?",
               "Name every function whose own body calls {t}.",
               "Who calls {t} directly? Give fully qualified names."),
}
KINDS = tuple(TEMPLATES)


@dataclass(frozen=True)
class Shape:
    modules: int = 8
    alias_rate: float = 0.3
    depth: int = 2
    untyped_share: float = 0.3

    def __post_init__(self):
        if self.modules < 2 or self.depth < 1 or not (0 <= self.alias_rate <= 1) or not (0 <= self.untyped_share <= 1):
            raise ValueError(f"bad shape {self}")


@dataclass
class SeededRepo:
    seed: int
    shape: Shape
    files: dict[str, str]
    leaf: str                       # qualified name of the function every level reaches
    method: str                     # qualified name of the method the method callers call
    levels: list[list[str]]         # levels[0] call the leaf, levels[k] call something in levels[k-1]
    method_callers: dict[str, bool]  # qualified name -> receiver annotated
    aliased: set[str]               # functions whose call to the level below goes through an alias
    templates: dict[str, int]       # kind -> template index the seed chose
    scenarios: dict[str, Scenario]

    def facts(self) -> dict:
        """What the generator put in, for reports: the shape and the counts it produced."""
        return {"seed": self.seed, **asdict(self.shape), "files": len(self.files),
                "lines": sum(t.count("\n") for t in self.files.values()),
                "aliased_direct": len(self.aliased & set(self.levels[0])), "aliased_all": len(self.aliased),
                "untyped": sum(not t for t in self.method_callers.values())}


def _names(rng: random.Random):
    pairs = [f"{v}_{n}" for v in VERBS for n in NOUNS]
    rng.shuffle(pairs)
    yield from pairs


def generate(seed: int, shape: Shape = Shape()) -> SeededRepo:
    # three streams, so a factor changes only what it names (D26): the structure depends on the
    # seed, modules and depth; aliases and untyped receivers each have their own stream, drawn so
    # a higher rate keeps every alias or untyped receiver of a lower one. A str seed is hashed
    # with sha512, the same on every run.
    rng = random.Random(f"{seed}:{shape.modules}:{shape.depth}")
    alias_rng = random.Random(f"{seed}:alias")
    alias_names = ("_".join(reversed(p.split("_"))) for p in _names(random.Random(f"{seed}:alias names")))   # never a verb_noun
    names = _names(rng)
    mods = [f"m{i}" for i in range(shape.modules)]
    body: dict[str, list[str]] = {m: [] for m in mods}
    imports: dict[str, dict[tuple, str]] = {m: {} for m in mods}   # (module, name) -> local name
    home: dict[str, str] = {}                                       # function name -> module

    leaf = next(names)
    cls = rng.choice(CLASSES)
    meth = next(names)
    body["m0"].append(f"def {leaf}(n):\n    return n + 1\n")
    body["m0"].append(f"class {cls}:\n    def {meth}(self, n):\n        return n * 2\n")
    home[leaf] = "m0"
    aliased: set[str] = set()

    def call(target: str, caller: str, in_mod: str) -> str:
        src = home[target]
        if src == in_mod:
            return target
        key = (src, target)
        if key not in imports[in_mod]:
            imports[in_mod][key] = next(alias_names) if alias_rng.random() < shape.alias_rate else target
        local = imports[in_mod][key]
        if local != target:
            aliased.add(caller)
        return local

    levels: list[list[str]] = []
    below = [leaf]
    for k in range(shape.depth):
        level = []
        for _ in range(3 if k == 0 else 2):
            name = next(names)
            target = rng.choice(below)
            mod = rng.choice(mods[int(home[target][1:]):])     # imports only point down
            home[name] = mod
            local = call(target, name, mod)
            body[mod].append(f"def {name}(n):\n    return {local}(n) + 1\n")
            level.append(name)
        levels.append(level)
        below = level

    order = random.Random(f"{seed}:untyped").sample(range(METHOD_CALLERS), METHOD_CALLERS)
    untyped = set(order[:round(METHOD_CALLERS * shape.untyped_share)])
    method_callers = {}
    for i in range(METHOD_CALLERS):
        name, param = next(names), rng.choice(NOUNS)
        mod = rng.choice(mods[1:])
        home[name] = mod
        if i in untyped:
            body[mod].append(f"def {name}({param}, n):\n    return {param}.{meth}(n)\n")
        else:
            local = imports[mod].setdefault(("m0", cls), cls)
            body[mod].append(f"def {name}({param}: {local}, n):\n    return {param}.{meth}(n)\n")
        method_callers[name] = i not in untyped

    for m in mods:
        for _ in range(2):
            body[m].append(f"def {next(names)}(n):\n    total = n\n    for i in range(3):\n"
                           f"        total += i\n    return total\n")
        rng.shuffle(body[m])

    files = {"app/__init__.py": ""}
    for m in mods:
        head = [f"from .{src} import {name}" + (f" as {local}" if local != name else "")
                for (src, name), local in sorted(imports[m].items())]
        files[f"app/{m}.py"] = ("\n".join(head) + "\n\n\n" if head else "") + "\n\n".join(body[m])

    q = lambda n: f"app.{home[n]}.{n}"          # noqa: E731
    leaf_q, meth_q = q(leaf), f"app.m0.{cls}.{meth}"
    qlevels = [[q(n) for n in lv] for lv in levels]
    expected = {"direct": frozenset(qlevels[0]), "impact": frozenset(n for lv in qlevels for n in lv),
                "method": frozenset(q(n) for n in method_callers)}
    target = {"direct": leaf_q, "impact": leaf_q, "method": meth_q}
    why = {"direct": "callers that import the leaf under another name", "impact": "levels of callers",
           "method": "callers whose receiver has no annotation"}
    templates = {k: rng.randrange(len(TEMPLATES[k])) for k in KINDS}
    scenarios = {k: Scenario(f"seed{seed}_{k}", TEMPLATES[k][templates[k]].format(t=target[k]), expected[k], why[k])
                 for k in KINDS}
    return SeededRepo(seed, shape, files, leaf_q, meth_q, qlevels,
                      {q(n): t for n, t in method_callers.items()}, {q(n) for n in aliased}, templates, scenarios)
