"""Changes to the catalog while an agent is running, and how the host tells what they touch.

The world applies a change before a given step. The host only sees the new catalog: which
tool was renamed is worked out from the two versions, nobody announces it (D20)."""

from __future__ import annotations

from dataclasses import dataclass, replace

from .catalog import Tool

KINDS = ("rename", "param", "remove", "describe")
Catalog = dict[str, Tool]


@dataclass(frozen=True)
class Change:
    step: int          # in force from this step on
    kind: str
    tool: str
    value: str = ""    # rename: new name; param: "name:type"; describe: new text


def parse_change(text: str) -> Change:
    """KIND:TOOL[:VALUE]@STEP, for example param:billing_create_refund:ticket_id:ticket_id@4"""
    body, at, step = text.rpartition("@")
    kind, _, rest = body.partition(":")
    tool, _, value = rest.partition(":")
    if not at or not step.isdigit() or kind not in KINDS or not tool or bool(value) == (kind == "remove"):
        raise ValueError(f"not a change: {text!r}, expected KIND:TOOL[:VALUE]@STEP")
    if kind == "param" and (value.count(":") != 1 or not all(value.split(":"))):
        raise ValueError(f"a new parameter is written name:type, got {value!r}")
    return Change(int(step), kind, tool, value)


def apply_change(catalog: Catalog, c: Change) -> Catalog:
    """A new catalog; the old one is left alone, so the host can compare the two."""
    if c.tool not in catalog:
        raise ValueError(f"no such tool: {c.tool}")
    if c.kind == "remove":
        return {n: t for n, t in catalog.items() if n != c.tool}
    old = catalog[c.tool]
    if c.kind == "rename":
        if c.value in catalog:
            raise ValueError(f"{c.value} already exists")
        out = {}
        for n, t in catalog.items():
            t = replace(t, confirm=c.value) if t.confirm == c.tool else t
            out[c.value if n == c.tool else n] = replace(t, name=c.value) if n == c.tool else t
        return out
    if c.kind == "param":
        name, type_ = c.value.split(":")
        if name in dict(old.params):
            raise ValueError(f"{c.tool} already has a parameter {name}")
        return {**catalog, c.tool: replace(old, params=(*old.params, (name, type_)))}
    if c.kind == "describe":
        return {**catalog, c.tool: replace(old, description=c.value)}
    raise ValueError(f"kind must be one of {', '.join(KINDS)}")


@dataclass(frozen=True)
class Diff:
    gone: frozenset[str]       # names that no longer exist, renamed ones included
    renamed: dict[str, str]
    changed: frozenset[str]    # same name, other parameters, products, write flag or confirming read
    reshaped: frozenset[str]   # the part of `changed` whose parameters differ: an old call is wrong now

    @property
    def touched(self) -> frozenset[str]:
        return self.gone | self.changed


def diff(old: Catalog, new: Catalog) -> Diff:
    """A tool counts as renamed if exactly one new tool is the same in everything but the name,
    and no other missing tool claims it. Anything less clear counts as gone."""
    def same(t: Tool) -> tuple:
        return t.description, t.params, t.produces, t.write

    gone, added = [n for n in old if n not in new], [n for n in new if n not in old]
    renamed = {}
    for g in gone:
        twins = [a for a in added if same(new[a]) == same(old[g])]
        if len(twins) == 1 and sum(same(old[x]) == same(old[g]) for x in gone) == 1:
            renamed[g] = twins[0]
    both = [n for n in old if n in new]
    changed = [n for n in both if (*same(old[n])[1:], old[n].confirm) != (*same(new[n])[1:], new[n].confirm)]
    return Diff(frozenset(gone), renamed, frozenset(changed),
                frozenset(n for n in changed if old[n].params != new[n].params))
