"""Day 6: seeded variants and the prompt vs ledger eval (D33 to D36)."""

import json

from ledger_agent.agent import LEDGER, PROMPT, run_task
from ledger_agent.cli import main
from ledger_agent.evaluate import WORKERS, eval_json, eval_markdown, find_drift, run_eval
from ledger_agent.ledger import Ledger
from ledger_agent.llm import FakeClient
from ledger_agent.scenario import SCENARIOS
from ledger_agent.variants import leaks, make_variant, substitute
from ledger_agent.workspace import Workspace


def test_seed_zero_is_the_scenario_unchanged():
    for name, sc in SCENARIOS.items():
        v = make_variant(name, 0)
        assert v.scenario is sc and v.mapping == {} and leaks(v) == []


def test_variants_are_deterministic_and_differ_by_seed():
    a, b = make_variant("release_notes", 1), make_variant("release_notes", 1)
    assert a.mapping == b.mapping and a.scenario.files == b.scenario.files
    assert make_variant("release_notes", 2).mapping != a.mapping


def test_every_token_changes_and_nothing_leaks():
    for name in SCENARIOS:
        for seed in range(1, 8):
            v = make_variant(name, seed)
            assert all(k != val for k, val in v.mapping.items()), (name, seed)
            assert leaks(v) == [], (name, seed, leaks(v))


def test_variant_keeps_shape_ids_kinds_and_reference_steps():
    for name, sc in SCENARIOS.items():
        v = make_variant(name, 3).scenario
        assert [r.id for r in v.requirements] == [r.id for r in sc.requirements]
        assert [r.check.kind for r in v.requirements] == [r.check.kind for r in sc.requirements]
        assert v.reference_steps == sc.reference_steps and v.name == sc.name
        assert len(v.files) == len(sc.files)


def test_starting_files_fail_the_same_checks_as_seed_zero():
    for name, sc in SCENARIOS.items():
        def failing(s):
            led = Ledger(list(s.requirements))
            led.check_all(Workspace.from_files(s.files))
            return [e["id"] for e in led.to_json() if e["status"] != "met"]
        assert failing(make_variant(name, 2).scenario) == failing(sc)


def test_regex_checks_get_the_escaped_version_and_ports_change_as_numbers():
    d = make_variant("docs_update", 2)
    r1 = d.scenario.requirements[0].check
    new = d.mapping["1.4.0"]
    assert r1.value == "^pip install acme==" + new.replace(".", r"\.") + "$"
    m = make_variant("config_migration", 1)
    port = m.scenario.requirements[2].check.value["equals"]
    assert isinstance(port, int) and port != 5432 and port == m.ints[5432]


def test_substitute_is_one_pass_and_leaves_bools_alone():
    assert substitute("a b", {"a": "b", "b": "c"}) == "b c"
    assert substitute({"debug": False, "n": 1, "p": 5432}, {}, {5432: 6432, 1: 9}) == \
        {"debug": False, "n": 9, "p": 6432}
    assert substitute([True], {}, {1: 9}) == [True]


def test_reference_passes_every_variant_in_both_modes():
    for name in SCENARIOS:
        for seed in range(4):
            v = make_variant(name, seed)
            for mode in (PROMPT, LEDGER):
                r = run_task(v.scenario, FakeClient(v.responses(WORKERS[name]["reference"]())), mode=mode)
                assert r.passed, (name, seed, mode, r.acceptance)


def test_eval_fake_summary_ledger_never_false_accepts():
    res = run_eval([0, 1, 2])
    n = sum(len(w) for w in WORKERS.values()) * 3
    p, l = res.summary(PROMPT), res.summary(LEDGER)
    assert p["runs"] == l["runs"] == n == 36
    assert l["false_accept_rate"] == 0.0 and p["false_accept_rate"] == 0.75
    assert p["pass_rate"] == 0.25 and l["pass_rate"] == round(33 / 36, 3)
    assert p["mean_rounds"] == 0.0 and l["mean_rounds"] == round(66 / 36, 2)
    assert res.drift == [] and res.leaks == [] and res.ok


def test_memorised_scripts_drift_but_ledger_still_never_false_accepts():
    res = run_eval([0, 1], memorised=True)
    assert res.drift and not res.ok
    assert not res.ledger_false_accepts
    seed1 = [r for r in res.rows if r.seed == 1 and r.mode == LEDGER]
    assert all(r.label == "FAIL" for r in seed1)


def test_find_drift_names_the_seed_and_ids():
    res = run_eval([0, 1], scenarios=["docs_update"])
    rows = list(res.rows)
    bad = rows[-1].__class__(**{**rows[-1].__dict__, "label": "FAIL", "failed_ids": ("R5",)})
    out = find_drift(rows[:-1] + [bad])
    assert len(out) == 1 and "seed 1 FAIL ['R5']" in out[0]


def test_eval_cli_formats_and_exit_codes(capsys):
    assert main(["eval", "--fake", "--seeds", "2", "--format", "json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["ok"] and data["ledger_false_accepts"] == [] and len(data["rows"]) == 48
    assert {s["mode"] for s in data["summary"]} == {"prompt", "ledger"}
    assert main(["eval", "--fake", "--seeds", "1", "--seed-start", "4", "--scenario", "config_migration",
                 "--format", "markdown"]) == 0
    out = capsys.readouterr().out
    assert out.startswith("## Eval: fake, seeds 4 to 4") and "| config_migration | ledger | 4 |" in out
    assert main(["eval", "--fake", "--seeds", "1"]) == 0
    assert "result: OK" in capsys.readouterr().out
    assert main(["eval", "--fake", "--seeds", "0"]) == 2
    assert main(["eval", "--fake", "--seed-start", "-1"]) == 2
    assert main(["eval", "--fake", "--max-rounds", "0"]) == 2


def test_eval_exit_4_when_ollama_down(monkeypatch, capsys):
    import ledger_agent.cli as cli
    monkeypatch.setattr(cli, "check_ollama", lambda m: (False, "down"))
    assert main(["eval", "--seeds", "1"]) == 4


def test_live_factory_passes_the_seed():
    from ledger_agent.evaluate import live_factory
    c = live_factory("qwen3:4b")(7)
    assert c.seed == 7 and c.model == "qwen3:4b"


def test_markdown_has_one_row_per_scope_and_mode():
    md = eval_markdown(run_eval([0]))
    assert md.count("\n| ") == 1 + 2 * (1 + len(SCENARIOS))
