"""Build a code graph from Python sources with `ast`, the way a code graph indexer does.

Nodes are modules, classes, functions and methods. Edges are calls, instantiates
(a class is called) and inherits. A call is resolved only through what the source
states: names defined in the module, imports (with aliases and relative levels),
`self.method()` and `super().method()` along the bases. Anything else, such as a
method on a local variable, is kept as an unresolved call site (D4), never guessed.
"""

from __future__ import annotations

import ast
import builtins
from dataclasses import dataclass, field
from pathlib import Path

FIXTURE = Path(__file__).resolve().parents[2] / "fixture"
BUILTINS = set(dir(builtins))


@dataclass(frozen=True)
class Node:
    qname: str
    kind: str      # module, class, function, method
    path: str
    line: int


@dataclass(frozen=True)
class Edge:
    src: str
    dst: str
    kind: str      # calls, instantiates, inherits
    path: str
    line: int


@dataclass(frozen=True)
class Unresolved:
    src: str
    text: str      # the call expression as written, e.g. "store.put"
    path: str
    line: int


@dataclass
class Graph:
    nodes: dict[str, Node] = field(default_factory=dict)
    edges: list[Edge] = field(default_factory=list)
    unresolved: list[Unresolved] = field(default_factory=list)
    bases: dict[str, list[str]] = field(default_factory=dict)

    def out(self, qname: str, kinds=("calls", "instantiates")) -> list[Edge]:
        return [e for e in self.edges if e.src == qname and e.kind in kinds]

    def into(self, qname: str, kinds=("calls", "instantiates")) -> list[Edge]:
        return [e for e in self.edges if e.dst == qname and e.kind in kinds]

    def stats(self) -> dict:
        kinds = {}
        for n in self.nodes.values():
            kinds[n.kind] = kinds.get(n.kind, 0) + 1
        ek = {}
        for e in self.edges:
            ek[e.kind] = ek.get(e.kind, 0) + 1
        return {"nodes": kinds, "edges": ek, "unresolved_calls": len(self.unresolved)}


def load_repo(root: Path = FIXTURE) -> dict[str, str]:
    """Every .py file under root, keyed by its path relative to root, in sorted order."""
    return {p.relative_to(root).as_posix(): p.read_text() for p in sorted(root.rglob("*.py"))
            if "__pycache__" not in p.parts}


def module_name(path: str) -> str:
    parts = path[:-3].split("/")
    if parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts)


def _package(path: str) -> str:
    mod = module_name(path)
    return mod if path.endswith("__init__.py") else mod.rpartition(".")[0]


def _relative(path: str, level: int, module: str | None) -> str:
    base = _package(path)
    for _ in range(level - 1):
        base = base.rpartition(".")[0]
    return ".".join(p for p in (base, module) if p)


class _Module:
    """What one file defines and imports, from the first pass."""

    def __init__(self, path: str, tree: ast.Module):
        self.path, self.tree, self.name = path, tree, module_name(path)
        self.imports: dict[str, str] = {}   # local name -> qualified target


def build(files: dict[str, str]) -> Graph:
    g = Graph()
    mods = []
    for path, src in files.items():
        tree = ast.parse(src, filename=path)
        m = _Module(path, tree)
        mods.append(m)
        g.nodes[m.name] = Node(m.name, "module", path, 1)
        for stmt in tree.body:
            _define(g, m, stmt, m.name, in_class=False)
            if isinstance(stmt, ast.Import):
                for a in stmt.names:
                    # `import shop.money` binds `shop`; `import shop.money as m` binds `m` to the module
                    m.imports[a.asname or a.name.split(".")[0]] = a.name if a.asname else a.name.split(".")[0]
            elif isinstance(stmt, ast.ImportFrom):
                target = _relative(path, stmt.level, stmt.module) if stmt.level else stmt.module
                for a in stmt.names:
                    m.imports[a.asname or a.name] = f"{target}.{a.name}"
    for m in mods:
        for cls, bases in list(g.bases.items()):
            if g.nodes[cls].path != m.path:
                continue
            resolved = []
            for b in bases:
                q = _resolve(g, m, b)
                if q and g.nodes.get(q, Node("", "", "", 0)).kind == "class":
                    resolved.append(q)
                    g.edges.append(Edge(cls, q, "inherits", m.path, b.lineno))
            g.bases[cls] = resolved
    for m in mods:
        _calls(g, m, m.tree.body, m.name, None)
    return g


def _define(g: Graph, m: _Module, stmt, scope: str, in_class: bool) -> None:
    if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
        q = f"{scope}.{stmt.name}"
        g.nodes[q] = Node(q, "method" if in_class else "function", m.path, stmt.lineno)
    elif isinstance(stmt, ast.ClassDef):
        q = f"{scope}.{stmt.name}"
        g.nodes[q] = Node(q, "class", m.path, stmt.lineno)
        g.bases[q] = list(stmt.bases)     # resolved after every module is known
        for s in stmt.body:
            _define(g, m, s, q, in_class=True)


def _resolve(g: Graph, m: _Module, expr) -> str | None:
    """Qualified name an expression stands for, from definitions and imports only."""
    if isinstance(expr, ast.Name):
        local = f"{m.name}.{expr.id}"
        if local in g.nodes:
            return local
        return m.imports.get(expr.id)
    if isinstance(expr, ast.Attribute):
        base = _resolve(g, m, expr.value)
        if base is None:
            return None
        q = f"{base}.{expr.attr}"
        return q if q in g.nodes else None
    return None


def lookup_method(g: Graph, cls: str, name: str, skip_self: bool = False) -> str | None:
    """Method `name` on `cls` or its bases, depth first in base order."""
    seen, stack = set(), [cls]
    first = True
    while stack:
        c = stack.pop(0)
        if c in seen:
            continue
        seen.add(c)
        if not (first and skip_self):
            q = f"{c}.{name}"
            if q in g.nodes:
                return q
        first = False
        stack = g.bases.get(c, []) + stack
    return None


def _calls(g: Graph, m: _Module, body, scope: str, cls: str | None) -> None:
    for stmt in body:
        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
            q = f"{scope}.{stmt.name}"
            for node in ast.walk(stmt):
                if isinstance(node, ast.Call):
                    _edge(g, m, q, cls, node)
        elif isinstance(stmt, ast.ClassDef):
            _calls(g, m, stmt.body, f"{scope}.{stmt.name}", f"{scope}.{stmt.name}")
        else:
            for node in ast.walk(stmt):
                if isinstance(node, ast.Call):
                    _edge(g, m, scope, cls, node)


def _edge(g: Graph, m: _Module, src: str, cls: str | None, call: ast.Call) -> None:
    f = call.func
    target = None
    if isinstance(f, ast.Name) and f.id in BUILTINS and f"{m.name}.{f.id}" not in g.nodes \
            and f.id not in m.imports:
        return                                     # len, sum, list: not part of the repo
    if isinstance(f, ast.Attribute) and cls is not None:
        if isinstance(f.value, ast.Name) and f.value.id == "self":
            target = lookup_method(g, cls, f.attr)
        elif (isinstance(f.value, ast.Call) and isinstance(f.value.func, ast.Name)
              and f.value.func.id == "super"):
            target = lookup_method(g, cls, f.attr, skip_self=True)
    if target is None:
        target = _resolve(g, m, f)
    if isinstance(f, ast.Name) and f.id == "super":
        return
    kind = g.nodes[target].kind if target in g.nodes else None
    if kind in ("function", "method"):
        g.edges.append(Edge(src, target, "calls", m.path, call.lineno))
    elif kind == "class":
        g.edges.append(Edge(src, target, "instantiates", m.path, call.lineno))
    else:
        g.unresolved.append(Unresolved(src, ast.unparse(f), m.path, call.lineno))
