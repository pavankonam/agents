"""A label per run, from WRONG to CLEAN, and the tool results it never used (D21).

A result is used when something it holds shows up later in the run: a path that a
later call reads or edits, a symbol that a later call asks about, or a name in the
final answer. For a grep the names it holds are the functions and classes around
its matching lines; for a read_file, every symbol defined in the file. A successful
edit is an action and always counts as used. A grep hint (D20) is graded apart
from its matches: it is used only if a later call takes one of the tools it
suggests on one of its symbols, since its names alone would make it look used
whenever the answer is right. Everything else was paid for, once when it came
back and again on every later turn, and not used.
"""

from __future__ import annotations

import json

from .index import Graph, enclosing

LABELS = ("WRONG", "ERRORS", "WASTEFUL", "CLEAN")
WASTE_SHARE = 0.25          # unused share of result tokens above which a right run is WASTEFUL
HOST_RULES = ("S1",)        # the host refused a stale graph: the agent did nothing wrong


def tokens(obj) -> int:
    return len(json.dumps(obj)) // 4        # as tools.tokens, without the import cycle


def _strings(obj):
    if isinstance(obj, str):
        yield obj
    elif isinstance(obj, dict):
        for v in obj.values():
            yield from _strings(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from _strings(v)


def _matches(out: dict):
    for m in out.get("matches", []):
        path, _, rest = m.partition(":")
        line, _, text = rest.partition(":")
        if line.isdigit():
            yield path, int(line), text.strip()


def leads(tool: str, args: dict, out: dict, graph: Graph, files: dict[str, str]) -> set[str]:
    """Paths and symbol names a result holds that a later step could use."""
    found = set()
    for s in _strings(out):
        head = s.split(":", 1)[0]
        if head in files:
            found.add(head)
        if s in graph.nodes:
            found.add(s)
    if tool == "read_file" and "error" not in out:
        found |= {q for q, n in graph.nodes.items() if n.path == out.get("path") and n.kind != "module"}
    for path, line, _ in _matches(out):
        found.add(path)
        q = enclosing(files.get(path, ""), path, line)
        if q:
            found.add(q)
    return found


def _refs(tool: str, args: dict, graph: Graph) -> set[str]:
    from .tools import resolve_symbol
    refs = set()
    if args.get("path"):
        refs.add(str(args["path"]).lstrip("./"))
    for key in ("symbol", "name"):
        if args.get(key):
            node, _ = resolve_symbol(graph, args[key])
            if node is not None:
                refs.add(node.qname)
    answer = args.get("answer") if tool == "finish" else None
    if isinstance(answer, str):
        answer = [a.strip() for a in answer.split(",")]
    for a in answer or []:
        node, _ = resolve_symbol(graph, a)
        if node is not None:
            refs.add(node.qname)
    return refs


def grade(passed: bool, rules: list[str], log: list[dict], messages: list[dict], graph: Graph,
          files: dict[str, str]) -> dict:
    """Label a run and list the results it never used."""
    steps, later_turns = [], []
    for i, m in enumerate(messages):
        if m["role"] == "tool":
            steps.append(m)
            later_turns.append(sum(x["role"] == "assistant" for x in messages[i + 1:]))
    calls = [c for m in messages if m["role"] == "assistant" for c in m.get("tool_calls", [])]
    unused = []
    for i, (e, m) in enumerate(zip(log, steps)):
        if e["tool"] == "finish":
            continue
        out = json.loads(m["content"])
        if e["tool"] == "edit_file" and out.get("ok"):
            continue
        hint = out.pop("hint", None) if e["tool"] == "grep" else None     # S1 has a hint too: a string
        size = e["tokens"]
        if hint is not None:
            size = tokens(out)
            took = any(c["function"]["name"] in s["try"]
                       and s["name"] in _refs(c["function"]["name"], c["function"]["arguments"], graph)
                       for c in calls[i + 1:] for s in hint["symbols"])
            if not took:
                ht = e["tokens"] - size
                unused.append({"call": i + 1, "tool": "grep hint", "tokens": ht, "repaid": ht * later_turns[i]})
        mine = leads(e["tool"], e["args"], out, graph, files)
        after = set()
        for c in calls[i + 1:]:
            after |= _refs(c["function"]["name"], c["function"]["arguments"], graph)
        if not mine & after:
            unused.append({"call": i + 1, "tool": e["tool"], "tokens": size, "repaid": size * later_turns[i]})
    total = sum(e["tokens"] for e in log)
    waste = sum(u["tokens"] for u in unused)
    agent_rules = [r for r in rules if r not in HOST_RULES]
    if not passed:
        label, reason = "WRONG", "the verdict failed"
    elif agent_rules:
        label, reason = "ERRORS", f"right after {', '.join(agent_rules)}"
    elif total and waste / total > WASTE_SHARE:
        label, reason = "WASTEFUL", f"right, {round(100 * waste / total)}% of result tokens unused"
    else:
        label, reason = "CLEAN", "right with no error" + (f", {waste} result tokens unused" if waste else "")
    return {"label": label, "reason": reason, "unused": unused, "unused_tokens": waste,
            "unused_context_tokens": sum(u["repaid"] for u in unused) + waste, "result_tokens": total}
