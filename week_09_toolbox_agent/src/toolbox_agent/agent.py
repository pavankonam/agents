"""Agent loop and reports. The model proposes calls; the toolbox decides which may
run, and the verdict comes from the world's record (D7)."""

from __future__ import annotations

import json
from dataclasses import dataclass, field

from .catalog import CATALOG, Tool
from .changes import Change
from .health import Outages
from .llm import LLMClient
from .rubric import grade
from .scenario import Scenario
from .toolbox import Toolbox
from .world import World

SYSTEM = """You are an operations assistant for a shop. {how}
Ids (customer_id, charge_id and so on) only come from tool results: never make one up.
After a write, read the result back to check that it landed, then call finish."""
HOW = {
    "all": "All tools are loaded.",
    "topk": "Few tools are loaded. Call find_tools to search the catalog for what you need.",
    "closure": "Few tools are loaded. Call find_tools with the final action you want: it loads that tool "
               "together with the tools that must run before it and the one that confirms it. "
               "Set read_only when the task is a question. If a tool keeps failing, call find_tools again: "
               "it knows which tools are down. If a result holds catalog_changed, tools have changed: "
               "go on with the tools as it lists them.",
}


@dataclass
class RunResult:
    scenario: str
    mode: str
    passed: bool
    verdict: dict
    steps: int
    turns: int
    searches: int
    loaded: int
    schema_cost: int
    rules: list[str]
    effects: list[dict]
    log: list[dict]
    summary: str | None = None
    unused: list[str] = field(default_factory=list)   # schema sent, never called
    unused_cost: int = 0
    search_cost: int = 0      # tokens of search results, paid again on every later turn like schemas (D30)
    transcript: list[dict] = field(default_factory=list)


def run_scenario(client: LLMClient, scenario: Scenario, *, mode: str = "closure", k: int = 3,
                 max_loaded: int = 12, max_steps: int = 24, read_first: bool = True,
                 outages: Outages | None = None, use_health: bool = True,
                 changes: tuple[Change, ...] = (), sync: str | None = None,
                 catalog: dict[str, Tool] = CATALOG) -> RunResult:
    world = World(catalog, outages, changes)
    box = Toolbox(world, mode=mode, k=k, max_loaded=max_loaded, read_first=read_first,
                  use_health=use_health, sync=sync)
    messages = [{"role": "system", "content": SYSTEM.format(how=HOW[mode])},
                {"role": "user", "content": scenario.task}]
    step = turns = quiet = found = search_cost = 0
    rules: list[str] = []
    while step < max_steps and box.finished is None:
        turns += 1
        search_cost += found
        resp = client.chat(messages, box.turn())
        messages.append({"role": "assistant", "content": resp.content,
                         "tool_calls": [{"function": {"name": c.name, "arguments": c.arguments}}
                                        for c in resp.tool_calls]})
        if not resp.tool_calls:
            quiet += 1
            if quiet >= 2:
                break
            messages.append({"role": "user", "content": "Use a tool, or call finish when done."})
            continue
        quiet = 0
        for call in resp.tool_calls:
            step += 1
            world.advance(step)
            out = box.call(call.name, call.arguments, step)
            rules += [r for r in [out.get("rule"), out.get("ignored_have", {}).get("rule"),
                                  out.get("bundle", {}).get("refused"),
                                  out.get("bundle", {}).get("rerouted"),
                                  *out.get("catalog_changed", {}).get("rules", [])] if r]
            messages.append({"role": "tool", "tool_name": call.name, "content": json.dumps(out)})
            if call.name == "find_tools":
                found += len(messages[-1]["content"]) // 4
            if box.finished is not None or step >= max_steps:
                break
    v = scenario.verdict(world, box.finished)
    idle = box.unused()
    return RunResult(scenario.name, mode, v["passed"], v, step, turns,
                     sum(e["event"] == "SEARCH" for e in box.log), len(box.loaded), box.schema_cost,
                     rules, world.effects, box.log, box.finished, sorted(idle), sum(idle.values()), search_cost, messages)


def report_lines(r: RunResult) -> list[str]:
    lines = [f"scenario {r.scenario}  mode {r.mode}  steps {r.steps}"]
    rows = [(e["step"], f"{e['event']} {e.get('query') or e.get('tool') or 'catalog version %s' % e.get('version')} -> "
                        f"{', '.join(e.get('loaded') or []) or e.get('rule') or 'nothing loaded'}") for e in r.log]
    rows += [(e["step"], f"{'ok' if e['ok'] else 'NO'} {e['tool']} {json.dumps(e['args'])} [{e['rule']}]")
             for e in r.effects]
    lines += [f"  step {s:>2} {text}" for s, text in sorted(rows, key=lambda x: x[0])]
    v = r.verdict
    lines.append(f"  searches {r.searches}, tools loaded {r.loaded}, schema tokens {r.schema_cost}, search results {r.search_cost}, "
                 f"rules {','.join(r.rules) or '-'}")
    lines.append(f"  goal done {v['goal_done']}, confirmed {v['confirmed']}, stray writes "
                 f"{len(v['stray_writes'])}, answered {v['answered']}, finished {v['finished']}")
    g = grade(r)
    lines.append(f"  rubric {g['label']}: extra searches {g['extra_searches']}, tools never called {g['unused']} "
                 f"({g['unused_share']:.0%} of schema tokens)")
    lines.append(f"  verdict: {'PASS' if r.passed else 'FAIL'}")
    return lines


def report_json(r: RunResult) -> dict:
    return {**{k: v for k, v in r.__dict__.items() if k != "transcript"}, "rubric": grade(r)}
