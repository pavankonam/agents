"""Agent loop and reports. The model asks the questions of the repository through
tools; the verdict compares its final answer with the hand written one (D5)."""

from __future__ import annotations

import json
from dataclasses import dataclass, field

from .index import Graph, build, load_repo
from .llm import LLMClient
from .rubric import grade
from .scenario import Scenario
from .tools import Workbench, tokens

SYSTEM = """You answer questions about a Python repository. {how}
Answer with fully qualified names such as shop.money.to_cents or shop.models.Order.total.
When you know the answer, call finish with the list of names and one sentence."""
HOW = {
    "graph": "You have code graph tools (find_symbol, callers, callees, subclasses) built from the source, "
             "and file tools (list_files, grep, read_file). Prefer the graph for who calls what. "
             "callers may also list possible callers and gaps it could not type: read those sites and "
             "include only the ones that really call the symbol.",
    "files": "You have file tools: list_files, grep and read_file.",
}
CHANGE_HOW = (" references lists every place a symbol's name is written: its definition, imports and calls. "
              "A call made through an import alias needs only its import changed.")
EDIT_HOW = " You can change a file with edit_file. Answer about the code as it is after your edits."
HINT_HOW = " When a grep pattern names a symbol the graph knows, the result carries a hint with the graph tools to try."


@dataclass
class RunResult:
    scenario: str
    mode: str
    passed: bool
    verdict: dict
    calls: int
    turns: int
    result_tokens: int      # tokens of tool results, once
    context_tokens: int     # schemas and earlier results, summed over every turn (D6)
    rules: list[str]
    log: list[dict]
    graph_calls: int = 0
    policy: str | None = None
    reindexed: list = field(default_factory=list)
    stale_answers: int = 0
    transcript: list[dict] = field(default_factory=list)
    hints: bool = False
    hinted: int = 0
    rubric: dict = field(default_factory=dict)      # label from WRONG to CLEAN and unused results (D21)


def run_scenario(client: LLMClient, scenario: Scenario, *, mode: str = "graph", max_calls: int = 16,
                 graph: Graph | None = None, files: dict[str, str] | None = None,
                 policy: str | None = None, hints: bool = False) -> RunResult:
    files = files if files is not None else load_repo()
    graph = graph if graph is not None else build(files)
    if policy is None and (scenario.edit is not None or scenario.change is not None):
        policy = "reindex"      # a question that edits needs the edit tool; the default policy is D14
    bench = Workbench(graph, files, mode, policy, change=scenario.change is not None, hints=hints)
    how = (HOW[mode] + (EDIT_HOW if policy else "") + (CHANGE_HOW if "references" in bench.tools else "")
           + (HINT_HOW if bench.hints else ""))
    messages = [{"role": "system", "content": SYSTEM.format(how=how)},
                {"role": "user", "content": scenario.question}]
    calls = turns = quiet = context = 0
    while calls < max_calls and bench.finished is None:
        turns += 1
        context += bench.schema_tokens() + sum(tokens(m["content"]) for m in messages if m["role"] == "tool")
        resp = client.chat(messages, bench.schemas())
        messages.append({"role": "assistant", "content": resp.content,
                         "tool_calls": [{"function": {"name": c.name, "arguments": c.arguments}}
                                        for c in resp.tool_calls]})
        if not resp.tool_calls:
            quiet += 1
            if quiet >= 2:
                break
            messages.append({"role": "user", "content": "Use a tool, or call finish with your answer."})
            continue
        quiet = 0
        for c in resp.tool_calls:
            calls += 1
            out = bench.call(c.name, c.arguments)
            messages.append({"role": "tool", "tool_name": c.name, "content": json.dumps(out)})
            if bench.finished is not None or calls >= max_calls:
                break
    v = scenario.verdict(graph, bench.finished, bench.files, files)
    graph_calls = sum(e["tool"] in ("find_symbol", "callers", "callees", "subclasses", "references") for e in bench.log)
    rules = [e["rule"] for e in bench.log if e["rule"]]
    rub = grade(v["passed"], rules, bench.log, messages, graph, files)
    return RunResult(scenario.name, mode, v["passed"], v, calls, turns, bench.result_tokens, context,
                     rules, bench.log, graph_calls, policy, bench.reindexed, bench.stale_answers, messages,
                     bench.hints, bench.hinted, rub)


def report_lines(r: RunResult) -> list[str]:
    lines = [f"scenario {r.scenario}  mode {r.mode}" + (f"  policy {r.policy}" if r.policy else "")]
    for i, e in enumerate(r.log, 1):
        lines.append(f"  call {i:>2} {e['tool']} {json.dumps(e['args'])} -> {e['tokens']} tokens"
                     + (f" [{e['rule']}]" if e["rule"] else ""))
    v = r.verdict
    lines.append(f"  calls {r.calls} (graph {r.graph_calls}), turns {r.turns}, result tokens {r.result_tokens}, "
                 f"context tokens {r.context_tokens}, rules {','.join(r.rules) or '-'}")
    lines.append(f"  missing {v['missing'] or '-'}, extra {v['extra'] or '-'}, "
                 f"unknown {[u['name'] for u in v['unknown']] or '-'}")
    ch = v.get("change")
    if ch is not None:
        lines.append(f"  change: tests {'pass' if ch.get('tests_pass') else 'FAIL ' + ch.get('test_error', '')}, "
                     f"old gone {ch.get('old_gone')}, new defined {ch.get('new_defined')}, "
                     f"lost callers {ch.get('lost_callers') or '-'}, "
                     f"new sites {[s['src'] + ' ' + s['kind'] for s in ch.get('new_sites', [])] or '-'}")
    if r.policy:
        lines.append(f"  edited {v['edited']}, reindexed {r.reindexed or '-'}, stale answers {r.stale_answers}")
    rb = r.rubric
    if rb:
        unused = ", ".join(f"call {u['call']} {u['tool']}" for u in rb["unused"]) or "-"
        lines.append(f"  rubric {rb['label']}: {rb['reason']}; unused results {rb['unused_tokens']} of "
                     f"{rb['result_tokens']} tokens ({unused})"
                     + (f", hints {r.hinted}" if r.hints else ""))
    lines.append(f"  verdict: {'PASS' if r.passed else 'FAIL'}")
    return lines


def report_json(r: RunResult) -> dict:
    return {k: v for k, v in r.__dict__.items() if k != "transcript"}
