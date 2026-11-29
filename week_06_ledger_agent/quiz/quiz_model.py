"""Quiz the agent through Ollama: do the scenario's task and hand off to the supervisor.

    python3 quiz/quiz_model.py --fake               # scripted runs, no Ollama
    python3 quiz/quiz_model.py [--model M] [--record PATH]

A run passes when the handoff was accepted and every requirement's check
passes on the final workspace, judged by a fresh acceptance ledger (D8). The
model's summary never decides it.

Live mode runs the model on every scenario twice: in ledger mode (the host
checks every requirement at finish and sends failures back with evidence)
and in prompt mode (the requirements are only in the prompt). Ledger mode
must pass. Prompt mode is reported, not required: a false accept there is
the failure this project measures, and it is counted on its own line.

--fake runs the scripted reference in both modes (both must pass) and every
control in scripted.CONTROLS, which must end exactly as its Expect says
(passed, end, rejections, false accept, refused, failing ids). The prompt
mode sloppy and clobber controls must be false accepts, which shows the
broken work is real and the ledger is what stops it.

Day 2 adds drafted ledgers (D15). Live mode also lets the model draft the
ledger from the brief, prints its coverage of the hidden acceptance ledger,
and runs the worker in ledger mode on that drafted ledger. The drafted run is
reported, not required: a gap in the draft is a finding about the model.
--fake also checks that the scripted reference drafter covers every hidden
requirement, and the drafted controls (full, repaired, gap, prompt only) run
with the other controls.

Day 3 adds teams (D18 to D23): planner, writer and reviewer over one
workspace, each handoff gated by its own slice of the ledger. --fake runs the
scripted reference team in both modes (both must pass) and every team control
(at least two must be false accepts, all from prompt mode). Live mode runs the
team through the model in both modes. In ledger mode the team must never be a
false accept (required); whether it passes is reported. Prompt mode is reported.

Day 4 adds deterministic replay (D24 to D28). --fake records the reference
and every control and replays each recording without a model (all must be
identical), then replays the reference against a tightened R5 check (must
diverge at step 6, the finish) and against a changed notes/fixes.txt (must
diverge at step 2, the read). Live mode records the ledger mode run and
replays it: the host side must reproduce it exactly (required).

Day 5 adds two scenarios (config_migration with JSON checks on nested keys,
docs_update with regex checks and line limits) and a grading rubric (D32).
--fake runs both new references in both modes, their drafted ledgers, 10 new
controls (each declares its rubric label) and their replays, then checks the
rubric over every scripted run: every reference grades PASS, no ledger mode
run on a given ledger grades FALSE_ACCEPT, and every scenario has a prompt
mode FALSE_ACCEPT that ledger mode turns into PASS_WITH_FIXES. Live runs print
a rubric line per run.

Day 6 adds seeded variants and an eval of prompt only vs ledger supervision
(D33 to D36). --fake runs the eval over seeds 0 to 2 with the scripted
workers and checks: no variant leaks an original token, the reference passes
every variant in both modes, ledger mode never false accepts, prompt mode
false accepts at least half of the runs, no scripted outcome drifts by seed,
and a memorised worker (scripts not renamed) does drift while ledger mode
still never false accepts. Live mode runs the model on the seed 1 variant of
every scenario in ledger mode: it must not be a false accept (required);
whether it passes is reported.

Day 7 adds `report` (D37 to D39). --fake records the seeds 0 to 2 eval as
rows in a temporary file and rebuilds it with `report`: every summary must
equal the eval's, with no drift and no leaks; the committed
results/*_eval.jsonl must rebuild into the table in results/RESULTS.md; and a
memorised recording must report drift. Live mode also records its seed 1
runs as rows and checks that `report` rebuilds them (required).

--record PATH appends one JSON report per run.

Exit codes: 0 all pass, 1 some failed, 4 Ollama not ready.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from ledger_agent.agent import LEDGER, PROMPT, report_json, report_lines, run_task  # noqa: E402
from ledger_agent.drafting import draft_ledger, draft_lines  # noqa: E402
from ledger_agent.llm import DEFAULT_MODEL, OllamaClient, check_ollama  # noqa: E402
from ledger_agent.scenario import SCENARIOS  # noqa: E402
from ledger_agent.scripted import (CONTROLS, TEAM_CONTROLS, check_control,  # noqa: E402
                                   check_team_control, reference_client, reference_drafter,
                                   reference_team_clients, run_control, run_team_control)
from ledger_agent.replay import recording, replay, with_check, with_file  # noqa: E402
from ledger_agent.team import ROLES, TEAMS, run_team, team_json, team_lines  # noqa: E402
from ledger_agent.rubric import grade  # noqa: E402
from ledger_agent.cli import grade_runs  # noqa: E402
from ledger_agent.evaluate import WORKERS, run_eval  # noqa: E402
from ledger_agent.variants import leaks, make_variant  # noqa: E402
from ledger_agent.report import load_rows, report_markdown, write_rows  # noqa: E402
from ledger_agent.evaluate import EvalResult, _row  # noqa: E402

RESULTS = Path(__file__).resolve().parents[1] / "results"


def _record(path, report, to_json=report_json):
    if path:
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(to_json(report), sort_keys=True) + "\n")


def run_fake(record: str | None = None, verbose: bool = False) -> tuple[int, int]:
    passed = total = 0
    for name in SCENARIOS:
        for mode in (LEDGER, PROMPT):
            r = run_task(SCENARIOS[name], reference_client(name), mode=mode, model="fake")
            _record(record, r)
            total += 1
            passed += r.passed
            print(f"{'PASS' if r.passed else 'FAIL'} reference {name} mode={mode} end={r.end} "
                  f"rounds={r.rounds}")
            if verbose or not r.passed:
                print("\n".join("    " + ln for ln in report_lines(r)))
    false_accepts = 0
    for name, c in CONTROLS.items():
        r = run_control(name)
        _record(record, r)
        miss = check_control(name, r)
        total += 1
        passed += not miss
        false_accepts += r.false_accept
        print(f"{'PASS' if not miss else 'FAIL'} control {name} ({c.mode}): end={r.end} "
              f"passed={r.passed} rejections={r.rejections} false_accept={r.false_accept}"
              + ("" if not miss else " | " + "; ".join(miss)))
    total += 1
    ok = false_accepts >= 2
    passed += ok
    print(f"{'PASS' if ok else 'FAIL'} false accepts among controls: {false_accepts} (need >= 2)")
    for name in SCENARIOS:
        d = draft_ledger(SCENARIOS[name], reference_drafter(name))
        total += 1
        ok = d.end == "done" and not d.missed and not d.rejected
        passed += ok
        print(f"{'PASS' if ok else 'FAIL'} reference draft {name}: covers {len(d.covered)}/"
              f"{len(d.covered) + len(d.missed)} hidden, rejected {len(d.rejected)}")
        if verbose or not ok:
            print("\n".join("    " + ln for ln in draft_lines(d)))
    for name in TEAMS:
        for mode in (LEDGER, PROMPT):
            r = run_team(SCENARIOS[name], reference_team_clients(name), mode=mode, model="fake")
            _record(record, r, team_json)
            total += 1
            passed += r.passed
            print(f"{'PASS' if r.passed else 'FAIL'} reference team {name} mode={mode} end={r.end}")
            if verbose or not r.passed:
                print("\n".join("    " + ln for ln in team_lines(r)))
    team_false = 0
    for name, c in TEAM_CONTROLS.items():
        r = run_team_control(name)
        _record(record, r, team_json)
        miss = check_team_control(name, r)
        total += 1
        passed += not miss
        team_false += r.false_accept and c.mode == PROMPT
        print(f"{'PASS' if not miss else 'FAIL'} team control {name} ({c.mode}): end={r.end} "
              f"passed={r.passed} false_accept={r.false_accept} approvals_refused={r.approvals_refused} "
              f"unfounded={r.unfounded}" + ("" if not miss else " | " + "; ".join(miss)))
    total += 1
    ok = team_false >= 2
    passed += ok
    print(f"{'PASS' if ok else 'FAIL'} prompt mode false accepts among team controls: {team_false} (need >= 2)")
    p, t = _replay_checks()
    p2, t2 = _rubric_checks()
    p3, t3 = _eval_checks()
    p4, t4 = _report_checks()
    return passed + p + p2 + p3 + p4, total + t + t2 + t3 + t4


def _round_trip(res) -> bool:
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        path = str(Path(d) / "rows.jsonl")
        write_rows(path, res)
        rep = load_rows([path])[res.model].result
    scopes = [None, *res.scenarios]
    return (len(rep.rows) == len(res.rows)
            and all(rep.summary(m, s) == res.summary(m, s) for s in scopes for m in (PROMPT, LEDGER)))


def _report_checks() -> tuple[int, int]:
    checks = []
    res = run_eval([0, 1, 2])
    checks.append((_round_trip(res), f"report: {len(res.rows)} recorded rows rebuild every eval summary"))
    files = sorted(str(p) for p in RESULTS.glob("*_eval.jsonl"))
    reps = load_rows(files) if files else {}
    table = (RESULTS / "RESULTS.md").read_text() if (RESULTS / "RESULTS.md").is_file() else ""
    checks.append((bool(reps) and report_markdown(reps) in table and all(m.result.ok for m in reps.values()),
                   f"report: committed rows ({', '.join(reps) or 'none'}) rebuild results/RESULTS.md"))
    mem = run_eval([0, 1], memorised=True)
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        path = str(Path(d) / "mem.jsonl")
        write_rows(path, mem)
        drift = load_rows([path])["fake"].result.drift
    checks.append((drift == mem.drift and len(drift) == 24,
                   f"report: a memorised recording reports the same drift ({len(drift)})"))
    for ok, msg in checks:
        print(f"{'PASS' if ok else 'FAIL'} {msg}")
    return sum(ok for ok, _ in checks), len(checks)


def _eval_checks() -> tuple[int, int]:
    checks = []
    seeds = [0, 1, 2]
    leaked = [f"{n}/{s}: {leaks(make_variant(n, s))}" for n in SCENARIOS for s in seeds
              if leaks(make_variant(n, s))]
    checks.append((not leaked, f"eval: no variant leaks an original token over seeds {seeds}"
                   + ("" if not leaked else " | " + "; ".join(leaked))))
    res = run_eval(seeds)
    refs = [r for r in res.rows if r.worker == "reference"]
    checks.append((all(r.passed for r in refs) and len(refs) == 2 * len(SCENARIOS) * len(seeds),
                   f"eval: reference passes {sum(r.passed for r in refs)}/{len(refs)} variant runs"))
    p, led = res.summary(PROMPT), res.summary(LEDGER)
    checks.append((not res.ledger_false_accepts,
                   f"eval: ledger false accept rate {led['false_accept_rate']} over {led['runs']} runs (need 0)"))
    checks.append((p["false_accept_rate"] >= 0.5,
                   f"eval: prompt false accept rate {p['false_accept_rate']} (need >= 0.5); "
                   f"pass rate prompt {p['pass_rate']} vs ledger {led['pass_rate']}, "
                   f"mean rounds ledger {led['mean_rounds']}"))
    checks.append((not res.drift, f"eval: scripted outcomes identical on every seed (drift {len(res.drift)})"))
    mem = run_eval([0, 1], memorised=True)
    checks.append((bool(mem.drift) and not mem.ledger_false_accepts,
                   f"eval: memorised worker drifts ({len(mem.drift)}) and ledger mode still never "
                   f"false accepts ({len(mem.ledger_false_accepts)})"))
    for ok, msg in checks:
        print(f"{'PASS' if ok else 'FAIL'} {msg}")
    return sum(ok for ok, _ in checks), len(checks)


def _rubric_checks() -> tuple[int, int]:
    passed = total = 0
    runs = [(n, grade(r)) for n, r in grade_runs()]
    refs = [g for n, g in runs if n.startswith("reference:")]
    ok = len(refs) == 2 * len(SCENARIOS) and all(g.label == "PASS" for g in refs)
    total += 1
    passed += ok
    print(f"{'PASS' if ok else 'FAIL'} rubric: {sum(g.label == 'PASS' for g in refs)}/{len(refs)} "
          f"reference runs grade PASS")
    bad = [n for n, g in runs if g.mode == LEDGER and g.ledger == "given" and g.label == "FALSE_ACCEPT"]
    total += 1
    passed += not bad
    print(f"{'PASS' if not bad else 'FAIL'} rubric: no ledger mode run on a given ledger grades "
          f"FALSE_ACCEPT" + ("" if not bad else " | " + ", ".join(bad)))
    for name in SCENARIOS:
        mine = [g for n, g in runs if g.scenario == name and not n.startswith("reference:")]
        fa = sum(g.mode == PROMPT and g.label == "FALSE_ACCEPT" for g in mine)
        fixed = sum(g.mode == LEDGER and g.ledger == "given" and g.label == "PASS_WITH_FIXES" for g in mine)
        ok = fa >= 1 and fixed >= 1
        total += 1
        passed += ok
        print(f"{'PASS' if ok else 'FAIL'} rubric {name}: prompt FALSE_ACCEPT {fa}, ledger PASS_WITH_FIXES {fixed}")
    return passed, total


def _replay_checks() -> tuple[int, int]:
    passed = total = 0
    bad = []
    for name in SCENARIOS:
        r = run_task(SCENARIOS[name], reference_client(name), mode=LEDGER, model="fake")
        res = replay(recording(r, SCENARIOS[name], 16, 3))
        if not res.identical:
            bad.append(f"reference {name}: {res.divergence.line() if res.divergence else res.files_differ}")
    for name, c in CONTROLS.items():
        res = replay(recording(run_control(name), SCENARIOS[c.scenario], 16, c.max_rounds))
        if not res.identical:
            bad.append(f"{name}: {res.divergence.line() if res.divergence else res.files_differ}")
    n = len(SCENARIOS) + len(CONTROLS)
    total += 1
    passed += not bad
    print(f"{'PASS' if not bad else 'FAIL'} replay: {n - len(bad)}/{n} recordings replay identically"
          + ("" if not bad else " | " + "; ".join(bad)))
    sc = SCENARIOS["release_notes"]
    lines = recording(run_task(sc, reference_client("release_notes"), mode=LEDGER, model="fake"), sc, 16, 3)
    tight = with_check(sc, "R5", {"kind": "max_lines", "path": "RELEASE_NOTES.md", "value": 3})
    for label, res, want in (
            ("tightened R5 check", replay(lines, scenario=tight), "step 6"),
            ("changed notes/fixes.txt", replay(lines, scenario=with_file(sc, "notes/fixes.txt", "FIX-101 only\n")),
             "step 2")):
        d = res.divergence
        ok = d is not None and d.where == want
        total += 1
        passed += ok
        print(f"{'PASS' if ok else 'FAIL'} replay with {label} diverges at {want}: "
              + (d.line() if d else "no divergence"))
    return passed, total


def run_live(model: str, record: str | None = None) -> tuple[int, int]:
    passed = total = 0
    false_accepts = 0
    seed_rows = EvalResult(model=model, seeds=[1], scenarios=list(SCENARIOS))
    for name, scenario in SCENARIOS.items():
        for mode in (LEDGER, PROMPT):
            r = run_task(scenario, OllamaClient(model), mode=mode, model=model)
            _record(record, r)
            print("\n".join(report_lines(r)))
            if mode == LEDGER:
                total += 1
                passed += r.passed
                res = replay(recording(r, scenario, 16, 3))
                total += 1
                passed += res.identical
                print(f"{'PASS' if res.identical else 'FAIL'} replay of the live ledger run without the model: "
                      + (res.divergence.line() if res.divergence else "identical"))
            else:
                false_accepts += r.false_accept
                print(f"(prompt mode is reported, not required: false accept={r.false_accept})")
        d = draft_ledger(scenario, OllamaClient(model))
        print("\n".join(draft_lines(d)))
        r = run_task(scenario, OllamaClient(model), mode=LEDGER, model=model, draft=d)
        _record(record, r)
        print("\n".join(report_lines(r)))
        false_accepts += r.false_accept
        print(f"(drafted ledger run is reported, not required: coverage {d.coverage():.2f}, "
              f"false accept={r.false_accept})")
        if name in TEAMS:
            for mode in (LEDGER, PROMPT):
                t = run_team(scenario, {role: OllamaClient(model) for role in ROLES}, mode=mode,
                             model=model)
                _record(record, t, team_json)
                print("\n".join(team_lines(t)))
                if mode == LEDGER:
                    total += 1
                    passed += not t.false_accept
                    print(f"(team ledger mode must not false accept: {t.false_accept}; "
                          f"passed={t.passed} is reported)")
                else:
                    false_accepts += t.false_accept
                    print(f"(team prompt mode is reported, not required: false accept={t.false_accept})")
        v = make_variant(name, 1)
        r = run_task(v.scenario, OllamaClient(model, seed=1), mode=LEDGER, model=model)
        _record(record, r)
        total += 1
        passed += not r.false_accept
        print(f"{'PASS' if not r.false_accept else 'FAIL'} seed 1 variant of {name} in ledger mode is not a "
              f"false accept (passed={r.passed} is reported): {grade(r).label}")
        seed_rows.rows.append(_row(r, 1, "model"))
    total += 1
    ok = _round_trip(seed_rows)
    passed += ok
    print(f"{'PASS' if ok else 'FAIL'} report rebuilds the {len(seed_rows.rows)} live seed 1 rows")
    print(f"false accepts (prompt mode, drafted ledgers, prompt teams): {false_accepts}")
    return passed, total


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--fake", action="store_true")
    ap.add_argument("--model", default=DEFAULT_MODEL)
    ap.add_argument("--record", metavar="PATH")
    ap.add_argument("-v", "--verbose", action="store_true")
    args = ap.parse_args(argv)
    if args.fake:
        passed, total = run_fake(args.record, args.verbose)
    else:
        ok, msg = check_ollama(args.model)
        if not ok:
            print(msg)
            return 4
        passed, total = run_live(args.model, args.record)
    print(f"{passed}/{total} checks passed")
    return 0 if passed == total else 1


if __name__ == "__main__":
    sys.exit(main())
