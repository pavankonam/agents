"""A simulated agent that prefers grep, as the CodeCompass study saw agents do (D20).

It is not a language model: it is a fixed habit, written as code so it reacts to
what the tools return. It greps for the symbol's last name first, always. Without
a hint, or when it is told to ignore hints, it reads every file the grep matched
and answers with the functions around the matching lines that are not a def or an
import; for "through other functions" or "inherit" it greps again for the names it
found until nothing is new. With a hint that names the asked symbol and the graph
tool the question needs, it calls that tool once, reads the files of any possible
callers, and answers with the edges and those possible callers. Gaps are left out,
as the scripted graph references leave them. It runs without Ollama.

Since day 6 a hint is checked after every grep, not only the first: a hint that
arrives on a later grep (a selective hint fires only where text search misses
something, D25) still sends it to the graph tool for the asked symbol. On the
fixture the first grep always carries the hint when hints are on, so day 5's
numbers do not move. `GraphFirstClient` is the other habit: it calls the graph
tool first and never greps (D24).
"""

from __future__ import annotations

import json
import re

from .index import enclosing, load_repo, module_name
from .llm import LLMResponse, ToolCall
from .tools import MAX_DEPTH

SKIP = ("def ", "async def ", "class ", "import ", "from ")
TARGET = re.compile(r"\b(?:shop|tests|app)(?:\.\w+)+")
DEEP_CUES = ("through other functions",)      # day 5's habit, kept as it was so wording can be measured (D24)


def _ask(question: str) -> tuple[str, bool, bool]:
    """The symbol asked about, whether the question is about inheritance, and whether it asks for levels."""
    target = TARGET.search(question).group(0).rstrip(".")
    inherit = "inherit" in question
    return target, inherit, inherit or any(c in question for c in DEEP_CUES)


class _Planned:
    """A client that runs a generator of tool calls, fed each tool result."""

    def chat(self, messages: list[dict], tools: list[dict]) -> LLMResponse:
        self.tools = {t["function"]["name"] for t in tools}
        last = json.loads(messages[-1]["content"]) if messages[-1]["role"] == "tool" else None
        try:
            name, args = self._gen.send(last) if self._started else next(self._gen)
        except StopIteration:
            return LLMResponse(content="(done)")
        self._started = True
        return LLMResponse(tool_calls=[ToolCall(name, args)])

    def _graph(self, tool: str, target: str, deep: bool):
        """Ask the graph once, read the files of possible callers, answer with edges and possible callers."""
        self.path_taken = "graph"
        args = {"symbol": target, **({"depth": MAX_DEPTH} if deep and tool == "callers" else {})}
        res = yield (tool, args)
        names = set(res.get("subclasses", [])) | {c["name"] for c in res.get("callers", [])}
        for path in dict.fromkeys(p["at"].split(":")[0] for p in res.get("possible", [])):
            yield ("read_file", {"path": path})
        names |= {p["name"] for p in res.get("possible", [])}
        yield ("finish", {"answer": sorted(names), "summary": f"from {tool}"})


class GraphFirstClient(_Planned):
    """Calls the graph tool the question needs first, with no grep (D24)."""

    def __init__(self, question: str, files: dict[str, str] | None = None):
        self.tools: set[str] = set()
        self.path_taken = ""
        target, inherit, deep = _ask(question)
        self._gen = self._graph("subclasses" if inherit else "callers", target, deep)
        self._started = False


class GrepFirstClient(_Planned):
    def __init__(self, question: str, files: dict[str, str] | None = None, follow_hints: bool = True):
        self.files = files if files is not None else load_repo()
        self.follow_hints = follow_hints
        self.tools: set[str] = set()
        self.path_taken = ""            # "graph" or "files", for reports
        self._gen = self._plan(question)
        self._started = False

    def _plan(self, question: str):
        target, inherit, deep = _ask(question)
        short = target.rsplit(".", 1)[-1]
        tool = "subclasses" if inherit else "callers"
        out = yield ("grep", {"pattern": _pattern([short], inherit)})
        if self._follows(out, target, tool, first=True):
            yield from self._graph(tool, target, deep)
            return
        self.path_taken = "files"
        names, asked, read = set(), {short}, set()
        while True:
            new = set()
            for path, line, text in _matches(out):
                if inherit:
                    m = re.match(r"class (\w+)\(", text)
                    if m:
                        new.add(f"{module_name(path)}.{m.group(1)}")
                    continue
                if path not in read:
                    read.add(path)
                    yield ("read_file", {"path": path})
                if not text.startswith(SKIP):
                    q = enclosing(self.files.get(path, ""), path, line)
                    if q:
                        new.add(q)
            names |= new
            frontier = sorted({n.rsplit(".", 1)[-1] for n in new} - asked)
            if not deep or not frontier:
                break
            asked |= set(frontier)
            out = yield ("grep", {"pattern": _pattern(frontier, inherit)})
            if self._follows(out, target, tool, first=False):
                yield from self._graph(tool, target, deep)
                return
        yield ("finish", {"answer": sorted(names), "summary": "from grep and the files it matched"})

    def _follows(self, out: dict, target: str, tool: str, first: bool) -> bool:
        """The first grep's hint must name the asked symbol; a later hint on any symbol is enough."""
        if not self.follow_hints or tool not in self.tools:
            return False
        syms = (out.get("hint") or {}).get("symbols", [])
        return any(tool in s["try"] and (s["name"] == target or not first) for s in syms)


def _pattern(names: list[str], inherit: bool) -> str:
    alt = names[0] if len(names) == 1 else "(" + "|".join(names) + ")"
    return rf"^class \w+\(.*\b{alt}\b" if inherit else rf"\b{alt}\b"


def _matches(out: dict):
    for m in out.get("matches", []):
        path, _, rest = m.partition(":")
        line, _, text = rest.partition(":")
        if line.isdigit():
            yield path, int(line), text.strip()


# the questions the simulation can ask: no edit, no change task
ADOPTION_SCENARIOS = ("callers_to_cents", "impact_connect", "subclasses_order", "callers_subtotal")
# setup: (mode, hints shown, hints followed)
SETUPS = {"files": ("files", False, False), "graph_no_hint": ("graph", False, False),
          "graph_hint_ignored": ("graph", True, False), "graph_hint": ("graph", True, True)}


def run_adoption(scenario: str, setup: str):
    from .agent import run_scenario
    from .scenario import SCENARIOS
    mode, hints, follow = SETUPS[setup]
    sc = SCENARIOS[scenario]
    client = GrepFirstClient(sc.question, follow_hints=follow)
    r = run_scenario(client, sc, mode=mode, hints=hints)
    return r, client.path_taken
