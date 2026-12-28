"""Command line. Exit codes: 0 pass, 1 fail (for report: the check found a difference), 2 usage error, 4 Ollama not ready."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .agent import report_json, report_lines, run_scenario
from .index import build, dangling, load_repo, reindex, stale_files
from .llm import DEFAULT_MODEL, OllamaClient, check_ollama
from .scenario import PROBE_EDITS, SCENARIOS
from .scripted import CONTROLS, check_control, run_control
from .sim import ADOPTION_SCENARIOS, SETUPS, run_adoption
from .tools import CHANGE_TOOLS, GRAPH_TOOLS, FILE_TOOLS, MODES, POLICIES, Workbench


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="code_graph_agent")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("index", help="build the graph of the fixture repository and print what it holds")
    q = sub.add_parser("query", help="call one graph or file tool by hand")
    q.add_argument("tool", choices=sorted({**GRAPH_TOOLS, **CHANGE_TOOLS, **FILE_TOOLS}))
    q.add_argument("arg", nargs="?", default="")
    q.add_argument("--depth", type=int, default=1)
    sub.add_parser("controls", help="run every scripted control, no Ollama")
    sub.add_parser("stale", help="apply the edit of callers_after_edit and ask callers to_cents under each policy")
    sub.add_parser("adoption", help="the grep-first agent on four questions: files, graph without and with hints")
    sd = sub.add_parser("seeded", help="files, graph and both over seeded repositories, by shape, no Ollama")
    sd.add_argument("--out", help="write every row as a JSON line to this file")
    sd.add_argument("--show", type=int, metavar="SEED", help="print the base shape repository of this seed")
    rp = sub.add_parser("report", help="rebuild the seeded results from recorded rows, no Ollama")
    rp.add_argument("paths", nargs="*", default=[str(ROWS)], help="files written by seeded --out (default: the recorded rows)")
    rp.add_argument("--check", action="store_true", help="rerun every row from its seed and compare field by field")
    rp.add_argument("--format", choices=("text", "markdown", "json"), default="text")
    rp.add_argument("--out", metavar="PATH", help="write the report here instead of printing it")
    r = sub.add_parser("run", help="ask a local model one question, or run one control")
    r.add_argument("--scenario", choices=sorted(SCENARIOS), default="callers_to_cents")
    r.add_argument("--mode", choices=sorted(MODES), default="graph")
    r.add_argument("--model", default=DEFAULT_MODEL)
    r.add_argument("--policy", choices=POLICIES, help="stale graph policy (default reindex for a question with an edit)")
    r.add_argument("--hints", action="store_true", help="add a graph hint to grep results that name a symbol")
    r.add_argument("--control", choices=sorted(CONTROLS), help="replay a scripted control instead")
    r.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)

    if a.cmd == "index":
        files = load_repo()
        g = build(files)
        print(f"{len(files)} files, {json.dumps(g.stats())}")
        for u in g.unresolved:
            reach = f" may reach {', '.join(u.targets)}" if u.targets else ""
            print(f"  {u.kind} {u.text} in {u.src} at {u.path}:{u.line}: {u.reason}{reach}")
        return 0
    if a.cmd == "query":
        files = load_repo()
        bench = Workbench(build(files), files, "graph", change=True)
        key = {"find_symbol": "name", "grep": "pattern", "read_file": "path"}.get(a.tool, "symbol")
        args = {} if a.tool == "list_files" else {key: a.arg}
        if a.tool in ("callers", "callees"):
            args["depth"] = a.depth
        print(json.dumps(bench.call(a.tool, args), indent=2))
        return 0
    if a.cmd == "controls":
        bad = 0
        for name, c in CONTROLS.items():
            res = run_control(name)
            diffs = check_control(name, res)
            bad += bool(diffs)
            print(f"{'ok ' if not diffs else 'BAD'} {name:<26} {c.mode:<5} {'PASS' if res.passed else 'FAIL'} "
                  f"{res.rubric['label']:<8} calls {res.calls:>2} context {res.context_tokens:>5}  {'; '.join(diffs) or c.note}")
        return 1 if bad else 0
    if a.cmd == "stale":
        return _stale()
    if a.cmd == "adoption":
        return _adoption()
    if a.cmd == "seeded":
        return _seeded(a.out, a.show)
    if a.cmd == "report":
        return _report(a.paths, a.check, a.format, a.out)
    if a.control:
        res = run_control(a.control)
    else:
        ok, msg = check_ollama(a.model)
        if not ok:
            print(msg)
            return 4
        res = run_scenario(OllamaClient(a.model), SCENARIOS[a.scenario], mode=a.mode, policy=a.policy,
                           hints=a.hints)
    print(json.dumps(report_json(res), indent=2) if a.json else "\n".join(report_lines(res)))
    return 0 if res.passed else 1


ROWS = Path(__file__).resolve().parents[2] / "results" / "seeded_rows.jsonl"


def _report(paths: list[str], do_check: bool, fmt: str, out: str | None) -> int:
    """Tables from recorded rows (D28); with --check every row is rerun (D29)."""
    from . import report as rep
    try:
        loaded = rep.load(paths)
    except rep.ReportError as e:
        print(f"report: {e}", file=sys.stderr)
        return 2
    if not loaded.rows:
        print("report: no rows in " + ", ".join(paths), file=sys.stderr)
        return 2
    checked = rep.check(loaded) if do_check else None
    text = (json.dumps(rep.report_json(loaded), indent=2, sort_keys=True) + "\n" if fmt == "json"
            else rep.report_markdown(loaded, checked) if fmt == "markdown"
            else "\n".join(rep.report_lines(loaded)) + "\n")
    if out:
        Path(out).parent.mkdir(parents=True, exist_ok=True)
        Path(out).write_text(text, encoding="utf-8")
    else:
        print(text, end="")
    if checked is not None:
        n, diffs = checked
        for d in diffs[:20]:
            print(f"DIFF {d}", file=sys.stderr)
        print(f"check: {n} rows rerun, {len(diffs)} differences", file=sys.stderr)
        return 1 if diffs else 0
    return 0


def _adoption() -> int:
    """The grep-first agent (D20) per question and setup, with its rubric label (D21)."""
    print(f"{'scenario':<18} {'setup':<18} {'took':<6} {'verdict':<7} {'label':<9} calls context unused")
    for name in ADOPTION_SCENARIOS:
        for setup in SETUPS:
            r, took = run_adoption(name, setup)
            rb = r.rubric
            print(f"{name:<18} {setup:<18} {took:<6} {'PASS' if r.passed else 'FAIL':<7} {rb['label']:<9} "
                  f"{r.calls:>5} {r.context_tokens:>7} {rb['unused_tokens']:>4}/{rb['result_tokens']}")
    return 0


def _seeded(out: str | None, show: int | None) -> int:
    """The eval over seeded repositories (D23 to D27): passed/runs and mean context tokens."""
    from .gen import generate
    from .seeded import run_grid, table_lines, write_rows
    if show is not None:
        repo = generate(show)
        for path, text in repo.files.items():
            print(f"# {path}\n{text}")
        for sc in repo.scenarios.values():
            print(f"# {sc.name}: {sc.question}\n#   {', '.join(sorted(sc.expected))}")
        return 0
    rows = run_grid()
    print("\n".join(table_lines(rows)))
    if out:
        write_rows(rows, out)
        print(f"{len(rows)} rows written to {out}")
    return 0


def _stale() -> int:
    """What each policy answers after the edit, and whether a partial rebuild matches a full one."""
    files = load_repo()
    sc = SCENARIOS["callers_after_edit"]
    path, old, new = sc.edit
    print(f"edit {path}: {old} -> {new}")
    ok = True
    for policy in POLICIES:
        bench = Workbench(build(files), files, "graph", policy)
        bench.call("edit_file", {"path": path, "old": old, "new": new})
        out = bench.call("callers", {"symbol": "shop.money.to_cents"})
        got = sorted(c["name"] for c in out.get("callers", []))
        right = set(got) == sc.expected
        print(f"  {policy:<8} " + (f"{out['rule']} {out['error']}" if "error" in out else
                                    f"{'right' if right else 'WRONG'} {', '.join(got)}"
                                    + (f"  (reindexed {', '.join(out['reindexed'])})" if "reindexed" in out else "")))
        ok &= (policy == "stale") != right if "error" not in out else policy == "refuse"
    g = build(files)
    for name, (p, o, n) in PROBE_EDITS.items():
        edited = dict(files, **{p: files[p].replace(o, n, 1)})
        full = build(edited)
        for follow in (True, False):
            part, done = reindex(g, edited, stale_files(g, edited), follow_importers=follow)
            same = set(part.edges) == set(full.edges) and set(part.unresolved) == set(full.unresolved)
            ok &= same or not follow
            print(f"  {name:<18} reindex {'with importers' if follow else 'that file only'}: {len(done)} "
                  f"file{'s' if len(done) != 1 else ''}, {'same as' if same else 'differs from'} a full rebuild, "
                  f"{len(dangling(part))} dangling edges")
    return 0 if ok else 1
