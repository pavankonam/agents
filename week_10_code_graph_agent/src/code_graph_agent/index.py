"""Build a code graph from Python sources with `ast`, the way a code graph indexer does.

Nodes are modules, classes, functions and methods. Edges are calls, instantiates
(a class is called) and inherits. A call is resolved only through what the source
states: names defined in the module, imports (with aliases and relative levels),
`self.method()` and `super().method()` along the bases, and since day 2 a method on
a value whose type the source states: a constructor call, a return or parameter
annotation, a literal (D9). Calls on built in values are dropped. Everything else
is kept as an unresolved site with a reason (D4): `untyped` when the receiver has
no stated type, `dynamic` for `getattr(...)()` and handler tables, with the
targets it may reach when the source lists them (D10), and since day 3 `missing`
when the call names something a repository module does not define, as after a
rename that missed a caller (D15). Nothing is guessed.

Each file's hash is stamped on the graph, so a query can tell when the source has
moved on from it (D13), and `reindex` rebuilds only the files that changed and the
files that import them (D14). Since day 4 every import line is kept as a site,
so a rename can be planned from the graph: the definition, each import and each
call that writes the name (D17).
"""

from __future__ import annotations

import ast
import builtins
import hashlib
from dataclasses import dataclass, field
from pathlib import Path

FIXTURE = Path(__file__).resolve().parents[2] / "fixture"
BUILTINS = set(dir(builtins))
BUILTIN = "builtins"     # type of a value built by a literal or a built in constructor (D9)
CONSTRUCTORS = {"dict", "list", "set", "tuple", "frozenset", "str", "int", "float", "bool", "bytes",
                "sorted", "len", "sum", "round", "abs", "repr", "format", "range", "enumerate", "zip"}
LITERALS = (ast.Dict, ast.List, ast.Set, ast.Tuple, ast.Constant, ast.JoinedStr, ast.DictComp,
            ast.ListComp, ast.SetComp, ast.GeneratorExp)
CALLABLE = ("function", "method")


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
    text: str      # the call expression as written, e.g. "order.subtotal"
    path: str
    line: int
    kind: str = "untyped"        # untyped: no stated type; dynamic: getattr or a table; missing: not defined
    name: str = ""               # the method name an untyped site calls, "" if none
    reason: str = ""
    targets: tuple | None = None  # dynamic only: what it may reach, None when the source does not say


@dataclass(frozen=True)
class ImportSite:
    path: str
    line: int
    local: str     # the name the import binds, e.g. "cents"
    target: str    # what it points at, e.g. "shop.money.to_cents"
    alias: bool    # written with `as`, so calls in this file use the local name (day 4)


@dataclass
class Graph:
    nodes: dict[str, Node] = field(default_factory=dict)
    edges: list[Edge] = field(default_factory=list)
    unresolved: list[Unresolved] = field(default_factory=list)
    bases: dict[str, list[str]] = field(default_factory=dict)
    returns: dict[str, frozenset | None] = field(default_factory=dict)   # function -> annotated type
    vars: dict[str, frozenset | None] = field(default_factory=dict)      # module global -> type
    attrs: dict[str, dict] = field(default_factory=dict)                 # class -> attribute -> type
    tables: dict[str, tuple] = field(default_factory=dict)               # global dict or list of callables
    builtin_calls: int = 0       # method calls on built in values, dropped like len and sum
    hashes: dict[str, str] = field(default_factory=dict)                 # path -> hash of the indexed text
    deps: dict[str, frozenset] = field(default_factory=dict)             # path -> names its imports point at
    imports: list[ImportSite] = field(default_factory=list)              # every import line, for a rename (D17)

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
        return {"nodes": kinds, "edges": ek, "unresolved_calls": len(self.unresolved),
                "untyped": sum(u.kind == "untyped" for u in self.unresolved),
                "dynamic": sum(u.kind == "dynamic" for u in self.unresolved),
                "missing": sum(u.kind == "missing" for u in self.unresolved),
                "builtin_receiver_calls": self.builtin_calls}


def file_hash(src: str) -> str:
    return hashlib.sha256(src.encode()).hexdigest()[:12]


def load_repo(root: Path = FIXTURE) -> dict[str, str]:
    """Every .py file under root, keyed by its path relative to root, in sorted order."""
    return {p.relative_to(root).as_posix(): p.read_text() for p in sorted(root.rglob("*.py"))
            if "__pycache__" not in p.parts}


def module_name(path: str) -> str:
    parts = path[:-3].split("/")
    if parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts)


def enclosing(src: str, path: str, line: int) -> str | None:
    """The innermost function, method or class whose body holds this line (day 5)."""
    try:
        tree = ast.parse(src)
    except SyntaxError:
        return None
    best = None

    def visit(body, prefix):
        nonlocal best
        for st in body:
            if isinstance(st, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                if st.lineno <= line <= (st.end_lineno or st.lineno):
                    best = prefix + [st.name]
                    visit(st.body, prefix + [st.name])
    visit(tree.body, [])
    return ".".join([module_name(path)] + best) if best else None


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
        self._bound: set[str] | None = None

    def bound(self) -> set[str]:
        """Every name the file binds anywhere: assignments, defs, parameters, imports, handlers."""
        if self._bound is None:
            b = set()
            for n in ast.walk(self.tree):
                if isinstance(n, ast.Name) and isinstance(n.ctx, (ast.Store, ast.Del)):
                    b.add(n.id)
                elif isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                    b.add(n.name)
                elif isinstance(n, ast.arg):
                    b.add(n.arg)
                elif isinstance(n, ast.alias):
                    b.add(n.asname or n.name.split(".")[0])
                elif isinstance(n, ast.ExceptHandler) and n.name:
                    b.add(n.name)
                elif isinstance(n, (ast.Global, ast.Nonlocal)):
                    b.update(n.names)
            self._bound = b
        return self._bound


def _union(*types):
    if not types or any(t is None for t in types):
        return None
    return frozenset().union(*types)


def build(files: dict[str, str]) -> Graph:
    g = Graph()
    mods, defs = [], {}
    for path, src in files.items():
        tree = ast.parse(src, filename=path)
        m = _Module(path, tree)
        mods.append(m)
        g.nodes[m.name] = Node(m.name, "module", path, 1)
        g.hashes[path] = file_hash(src)
        for stmt in tree.body:
            _define(g, m, stmt, m.name, None, defs)
            if isinstance(stmt, ast.Import):
                for a in stmt.names:
                    # `import shop.money` binds `shop`; `import shop.money as m` binds `m` to the module
                    m.imports[a.asname or a.name.split(".")[0]] = a.name if a.asname else a.name.split(".")[0]
                    g.imports.append(ImportSite(path, stmt.lineno, a.asname or a.name.split(".")[0], a.name,
                                                bool(a.asname)))
            elif isinstance(stmt, ast.ImportFrom):
                target = _relative(path, stmt.level, stmt.module) if stmt.level else stmt.module
                for a in stmt.names:
                    m.imports[a.asname or a.name] = f"{target}.{a.name}"
                    g.imports.append(ImportSite(path, stmt.lineno, a.asname or a.name, f"{target}.{a.name}",
                                                bool(a.asname)))
        g.deps[path] = frozenset(m.imports.values()) | frozenset(
            a.name for s in tree.body if isinstance(s, ast.Import) for a in s.names)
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
    # types the source states, in an order where each pass can use the ones before it (D9)
    for q, (m, fn, _) in defs.items():
        if g.nodes[q].kind in CALLABLE:
            g.returns[q] = _annotation(g, m, fn.returns) if fn.returns is not None else None
    for m in mods:
        _globals(g, m)
    for q, (m, node, _) in defs.items():
        if g.nodes[q].kind == "class":
            _class_attrs(g, m, q, node)
    for m in mods:
        _calls(g, m, m.tree.body, m.name, None)
    return g


def _define(g: Graph, m: _Module, stmt, scope: str, cls: str | None, defs: dict) -> None:
    if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
        q = f"{scope}.{stmt.name}"
        g.nodes[q] = Node(q, "method" if cls else "function", m.path, stmt.lineno)
        defs[q] = (m, stmt, cls)
    elif isinstance(stmt, ast.ClassDef):
        q = f"{scope}.{stmt.name}"
        g.nodes[q] = Node(q, "class", m.path, stmt.lineno)
        g.bases[q] = list(stmt.bases)     # resolved after every module is known
        defs[q] = (m, stmt, None)
        for s in stmt.body:
            _define(g, m, s, q, q, defs)


def _resolve(g: Graph, m: _Module, expr) -> str | None:
    """Qualified name an expression stands for, from definitions and imports only."""
    if isinstance(expr, ast.Name):
        local = f"{m.name}.{expr.id}"
        if local in g.nodes:
            return local
        target = m.imports.get(expr.id)
        return target if target in g.nodes else None     # an import of a name nobody defines is no node
    if isinstance(expr, ast.Attribute):
        base = _resolve(g, m, expr.value)
        if base is None:
            return None
        q = f"{base}.{expr.attr}"
        return q if q in g.nodes else None
    return None


def _var(g: Graph, m: _Module, expr) -> str | None:
    """Qualified name of a module global an expression names, like `CODES` or `pricing.CODES`."""
    if isinstance(expr, ast.Name):
        q = f"{m.name}.{expr.id}"
        return q if q in g.vars else (m.imports.get(expr.id) if m.imports.get(expr.id) in g.vars else None)
    if isinstance(expr, ast.Attribute):
        base = _resolve(g, m, expr.value)
        q = f"{base}.{expr.attr}" if base else None
        return q if q in g.vars else None
    return None


def _annotation(g: Graph, m: _Module, ann):
    """Type an annotation names: a class of the repo, a built in, or None for anything else."""
    if isinstance(ann, ast.Constant) and isinstance(ann.value, str):
        try:
            ann = ast.parse(ann.value, mode="eval").body
        except SyntaxError:
            return None
    if isinstance(ann, ast.Constant) and ann.value is None:
        return frozenset({BUILTIN})
    q = _resolve(g, m, ann)
    if q and g.nodes[q].kind == "class":
        return frozenset({q})
    if isinstance(ann, ast.Name) and ann.id in BUILTINS and q is None:
        return frozenset({BUILTIN})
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


def _mro(g: Graph, cls: str) -> list[str]:
    out, stack = [], [cls]
    while stack:
        c = stack.pop(0)
        if c not in out:
            out.append(c)
            stack = g.bases.get(c, []) + stack
    return out


def methods_of(g: Graph, cls: str) -> list[str]:
    """Every method a value of `cls` has, each name looked up along the bases."""
    names = sorted({q.rsplit(".", 1)[-1] for c in _mro(g, cls) for q, n in g.nodes.items()
                    if n.kind == "method" and q.rpartition(".")[0] == c})
    return [lookup_method(g, cls, n) for n in names]


def _attr_type(g: Graph, cls: str, attr: str):
    for c in _mro(g, cls):
        if attr in g.attrs.get(c, {}):
            return g.attrs[c][attr]
    return None


def _typeof(g: Graph, m: _Module, e, env: dict, cls: str | None):
    """Type of an expression as a set of classes (or BUILTIN), None when the source does not say."""
    if isinstance(e, LITERALS):
        return frozenset({BUILTIN})
    if isinstance(e, ast.Name):
        if e.id in env:
            return env[e.id][0]
        if e.id == "self" and cls:
            return frozenset({cls})
        q = _var(g, m, e)
        return g.vars[q] if q else None
    if isinstance(e, ast.IfExp):
        return _union(_typeof(g, m, e.body, env, cls), _typeof(g, m, e.orelse, env, cls))
    if isinstance(e, ast.Attribute):
        q = _var(g, m, e)
        if q:
            return g.vars[q]
        base = _typeof(g, m, e.value, env, cls)
        if not base or BUILTIN in base:
            return None
        return _union(*[_attr_type(g, c, e.attr) for c in sorted(base)])
    if isinstance(e, ast.Call):
        kind, targets, _, _ = _targets(g, m, e, env, cls)
        if kind == "builtin":
            f = e.func
            return frozenset({BUILTIN}) if isinstance(f, ast.Name) and f.id in CONSTRUCTORS else None
        if kind == "edges":
            return _union(*[frozenset({t}) if g.nodes[t].kind == "class" else g.returns.get(t)
                            for t in targets])
    return None


def _env(g: Graph, m: _Module, fn, cls: str | None) -> dict:
    """Local name -> (type, reason when untyped), from parameters and every binding in the body."""
    env = {}
    a = fn.args
    params = a.posonlyargs + a.args + a.kwonlyargs
    for i, p in enumerate(params):
        if cls and i == 0 and p.arg in ("self", "cls"):
            env[p.arg] = (frozenset({cls}), "")
        elif p.annotation is not None:
            t = _annotation(g, m, p.annotation)
            env[p.arg] = (t, "" if t else f"`{p.arg}` is annotated as `{ast.unparse(p.annotation)}`, "
                                          "which names no class of the repository")
        else:
            env[p.arg] = (None, f"`{p.arg}` is a parameter with no annotation")
    for p in (a.vararg, a.kwarg):
        if p:
            env[p.arg] = (frozenset({BUILTIN}), "")
    binds = []
    for node in ast.walk(fn):
        if isinstance(node, ast.Assign):
            for t in node.targets:
                if isinstance(t, ast.Name):
                    binds.append((node.lineno, t.id, node.value, None))
                elif isinstance(t, (ast.Tuple, ast.List)):
                    for el in t.elts:
                        if isinstance(el, ast.Name):
                            binds.append((node.lineno, el.id, None, f"`{el.id}` is unpacked at line {node.lineno}"))
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            binds.append((node.lineno, node.target.id, node.annotation, "annotation"))
        elif isinstance(node, ast.AugAssign) and isinstance(node.target, ast.Name):
            binds.append((node.lineno, node.target.id, None, f"`{node.target.id}` is changed in place at line "
                                                             f"{node.lineno}"))
        elif isinstance(node, (ast.For, ast.AsyncFor, ast.comprehension)):
            for el in ast.walk(node.target):
                if isinstance(el, ast.Name):
                    binds.append((getattr(node, "lineno", fn.lineno), el.id, None, f"`{el.id}` is a loop variable"))
        elif isinstance(node, (ast.withitem,)) and isinstance(node.optional_vars, ast.Name):
            binds.append((fn.lineno, node.optional_vars.id, None, f"`{node.optional_vars.id}` is bound by `with`"))
        elif isinstance(node, (ast.Global, ast.Nonlocal)):
            for n in node.names:
                binds.append((node.lineno, n, None, f"`{n}` is declared {type(node).__name__.lower()}"))
    for line, name, value, why in sorted(binds, key=lambda b: b[0]):
        if why == "annotation":
            t = _annotation(g, m, value)
            why = "" if t else f"`{name}` is annotated with no class of the repository at line {line}"
        elif value is not None:
            t = _typeof(g, m, value, env, cls)
            why = "" if t else f"`{name}` is assigned from `{ast.unparse(value)}` at line {line}, which has no " \
                               "type the source states"
        else:
            t = None
        old_t, old_why = env.get(name, (frozenset(), ""))
        env[name] = (_union(old_t, t), old_why or why)
    return env


def _globals(g: Graph, m: _Module) -> None:
    declared = {n for node in ast.walk(m.tree) if isinstance(node, ast.Global) for n in node.names}
    for stmt in m.tree.body:
        if not isinstance(stmt, ast.Assign):
            continue
        for t in stmt.targets:
            if not isinstance(t, ast.Name):
                continue
            q = f"{m.name}.{t.id}"
            typ = None if t.id in declared else _typeof(g, m, stmt.value, {}, None)
            g.vars[q] = _union(g.vars[q], typ) if q in g.vars else typ
            items = (stmt.value.values if isinstance(stmt.value, ast.Dict) else
                     stmt.value.elts if isinstance(stmt.value, (ast.List, ast.Tuple)) else [])
            found = [_resolve(g, m, v) for v in items]
            if found and all(f and g.nodes[f].kind in CALLABLE + ("class",) for f in found):
                g.tables[q] = tuple(dict.fromkeys(found))


def _class_attrs(g: Graph, m: _Module, q: str, node: ast.ClassDef) -> None:
    attrs = g.attrs.setdefault(q, {})

    def put(name, typ):
        attrs[name] = _union(attrs[name], typ) if name in attrs else typ

    for s in node.body:
        if isinstance(s, ast.Assign):
            for t in s.targets:
                if isinstance(t, ast.Name):
                    put(t.id, _typeof(g, m, s.value, {}, q))
    for s in node.body:
        if isinstance(s, (ast.FunctionDef, ast.AsyncFunctionDef)):
            env = _env(g, m, s, q)
            for a in ast.walk(s):
                if isinstance(a, ast.Assign):
                    for t in a.targets:
                        if (isinstance(t, ast.Attribute) and isinstance(t.value, ast.Name)
                                and t.value.id == "self"):
                            put(t.attr, _typeof(g, m, a.value, env, q))


def _calls(g: Graph, m: _Module, body, scope: str, cls: str | None) -> None:
    for stmt in body:
        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
            q = f"{scope}.{stmt.name}"
            env = _env(g, m, stmt, cls)
            for node in ast.walk(stmt):
                if isinstance(node, ast.Call):
                    _edge(g, m, q, cls, node, env)
        elif isinstance(stmt, ast.ClassDef):
            _calls(g, m, stmt.body, f"{scope}.{stmt.name}", f"{scope}.{stmt.name}")
        else:
            for node in ast.walk(stmt):
                if isinstance(node, ast.Call):
                    _edge(g, m, scope, cls, node, {})


def _why(e, env: dict) -> str:
    if isinstance(e, ast.Name) and e.id in env and env[e.id][1]:
        return env[e.id][1]
    return f"`{ast.unparse(e)}` has no type the source states"


def _targets(g: Graph, m: _Module, call: ast.Call, env: dict, cls: str | None):
    """(kind, targets, method name, reason): kind is builtin, edges, untyped or dynamic."""
    f = call.func
    if (isinstance(f, ast.Name) and f.id in BUILTINS and f"{m.name}.{f.id}" not in g.nodes
            and f.id not in m.imports and f.id not in env):
        return "builtin", (), "", ""                     # len, sum, list: not part of the repo
    if isinstance(f, ast.Attribute) and cls is not None:
        t = None
        if isinstance(f.value, ast.Name) and f.value.id == "self":
            t = lookup_method(g, cls, f.attr)
        elif (isinstance(f.value, ast.Call) and isinstance(f.value.func, ast.Name)
              and f.value.func.id == "super"):
            t = lookup_method(g, cls, f.attr, skip_self=True)
        if t:
            return "edges", (t,), "", ""
    q = _resolve(g, m, f)
    if q and g.nodes[q].kind in CALLABLE + ("class",):
        return "edges", (q,), "", ""
    if isinstance(f, ast.Attribute):
        recv = _typeof(g, m, f.value, env, cls)
        if recv is None:
            return "untyped", (), f.attr, _why(f.value, env)
        classes = sorted(recv - {BUILTIN})
        if not classes:
            return "builtin", (), f.attr, ""             # a dict's .get, a list's .append (D9)
        found = [lookup_method(g, c, f.attr) for c in classes]
        if all(found):
            return "edges", tuple(dict.fromkeys(found)), "", ""
        return "untyped", (), f.attr, (f"`{ast.unparse(f.value)}` is typed as {', '.join(classes)}, "
                                       f"which has no method {f.attr}")
    if (isinstance(f, ast.Call) and isinstance(f.func, ast.Name) and f.func.id == "getattr"
            and f.func.id not in env and f.args):
        obj = f.args[0]
        recv = _typeof(g, m, obj, env, cls)
        classes = sorted((recv or frozenset()) - {BUILTIN})
        if recv is not None and classes:
            reach = tuple(dict.fromkeys(x for c in classes for x in methods_of(g, c)))
            return "dynamic", reach, "", (f"getattr on `{ast.unparse(obj)}` ({', '.join(classes)}) picks the "
                                          f"method by a value at run time, one of {len(reach)}")
        return "dynamic", None, "", f"getattr on `{ast.unparse(obj)}`, whose type the source does not state"
    if isinstance(f, ast.Subscript):
        tq = _var(g, m, f.value)
        if tq in g.tables:
            reach = g.tables[tq]
            return "dynamic", reach, "", (f"called through the table {tq.rsplit('.', 1)[-1]}, which holds "
                                          f"{', '.join(reach)}")
        return "dynamic", None, "", f"called through `{ast.unparse(f.value)}`, whose contents the index does not know"
    gone = _missing(g, m, f)
    if gone:
        return "missing", (), "", (f"`{ast.unparse(f)}` names {gone}, which the repository does not define"
                                   if gone.rpartition(".")[0] != m.name else
                                   f"`{ast.unparse(f)}` is not defined, imported or bound anywhere in {m.name}")
    return "untyped", (), "", f"`{ast.unparse(f)}` has no type the source states"


def _missing(g: Graph, m: _Module, f) -> str | None:
    """The name a call points at inside a repository module that defines no such thing (D15)."""
    if isinstance(f, ast.Name) and f"{m.name}.{f.id}" not in g.nodes:
        t = m.imports.get(f.id)
        if t and t not in g.nodes and g.nodes.get(t.rpartition(".")[0], Node("", "", "", 0)).kind == "module":
            return t
        if t is None and f.id not in BUILTINS and f.id not in m.bound():
            return f"{m.name}.{f.id}"         # a NameError at run time, as after a rename in the same file
    if isinstance(f, ast.Attribute):
        base = _resolve(g, m, f.value)
        if base and g.nodes[base].kind == "module" and f"{base}.{f.attr}" not in g.nodes:
            return f"{base}.{f.attr}"
    return None


def _edge(g: Graph, m: _Module, src: str, cls: str | None, call: ast.Call, env: dict) -> None:
    kind, targets, name, reason = _targets(g, m, call, env, cls)
    if kind == "builtin":
        g.builtin_calls += isinstance(call.func, ast.Attribute)
        return
    if kind == "edges":
        for t in targets:
            g.edges.append(Edge(src, t, "instantiates" if g.nodes[t].kind == "class" else "calls",
                                m.path, call.lineno))
        return
    g.unresolved.append(Unresolved(src, ast.unparse(call.func), m.path, call.lineno, kind, name, reason,
                                   targets if kind == "dynamic" else None))


# stale graphs (day 3)

def stale_files(g: Graph, files: dict[str, str]) -> list[str]:
    """Files whose text is not the text the graph was built from, new files and removed files too (D13)."""
    return sorted({p for p, src in files.items() if g.hashes.get(p) != file_hash(src)} | (set(g.hashes) - set(files)))


def importers(g: Graph, paths) -> list[str]:
    """Files whose imports point into a module defined by one of these paths."""
    mods = {n.qname for n in g.nodes.values() if n.kind == "module" and n.path in set(paths)}
    return sorted(p for p, deps in g.deps.items() if p not in set(paths)
                  and any(d == mod or d.startswith(mod + ".") for d in deps for mod in mods))


def dangling(g: Graph) -> list[Edge]:
    """Edges that point at a symbol the graph no longer has."""
    return [e for e in g.edges if e.dst not in g.nodes or e.src not in g.nodes]


def reindex(g: Graph, files: dict[str, str], paths, follow_importers: bool = True) -> tuple[Graph, list[str]]:
    """Rebuild only these files, and with follow_importers the files that import them (D14).

    Nodes, edges and unresolved sites of every other file are kept from the old graph
    as they were. The type tables come from the new text. Returns the graph and the
    files that were rebuilt.
    """
    paths, fresh = set(paths), build(files)
    if follow_importers:
        # importers in the old graph (a removed import still counts) and in the new text
        paths |= set(importers(g, paths)) | set(importers(fresh, paths))
    keep = lambda path: path not in paths   # noqa: E731
    out = Graph()
    out.nodes = {q: n for q, n in g.nodes.items() if keep(n.path)}
    out.nodes.update({q: n for q, n in fresh.nodes.items() if not keep(n.path)})
    out.edges = [e for e in g.edges if keep(e.path)] + [e for e in fresh.edges if not keep(e.path)]
    out.unresolved = [u for u in g.unresolved if keep(u.path)] + [u for u in fresh.unresolved if not keep(u.path)]
    out.hashes = {p: h for p, h in g.hashes.items() if keep(p)}
    out.hashes.update({p: h for p, h in fresh.hashes.items() if not keep(p)})
    out.imports = [i for i in g.imports if keep(i.path)] + [i for i in fresh.imports if not keep(i.path)]
    out.deps = {p: d for p, d in g.deps.items() if keep(p)}
    out.deps.update({p: d for p, d in fresh.deps.items() if not keep(p)})
    out.bases, out.returns, out.vars = fresh.bases, fresh.returns, fresh.vars
    out.attrs, out.tables, out.builtin_calls = fresh.attrs, fresh.tables, fresh.builtin_calls
    return out, sorted(p for p in paths if p in files)
