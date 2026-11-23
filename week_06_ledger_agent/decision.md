# Decision Log: Ledger Agent

Each entry: what was decided, why, and what else was considered. New entries are appended at the bottom.

## D1. Project topic: requirements as executable checks, not prompt text (2026-11-23)

**Decision:** Build a worker agent whose handoff is accepted only when every requirement's host side check passes, and compare it with the same worker under a prompt only supervisor.
**Why:** The freshest technical item of the week was a report that nearly half of multi agent supervisory rules live only in prompts and that a requirement ledger with host side acceptance tests catches what prompt supervision misses. Reuters on bank agent controls made the same point from practice ("written instructions alone may not prevent unwanted actions"). It is small enough for 7 days, measurable with a fake LLM, and the next step in the series after checking calls (01), loading (02), completion (03), claims (04) and side effects (05).
**Alternatives:** A tool gateway with credentials and approval flows (LangSmith Tool Gateway; overlaps week 01 heavily), deterministic replay as the whole project (Tether 0.4.0; folded in as day 4 instead), sandboxed code execution in microVMs (needs more than the standard library and a laptop VM story), OpenTelemetry tracing of agents (useful plumbing, little to measure).

## D2. Same stack as weeks 01 to 05 (2026-11-23)

**Decision:** Python 3.10+, standard library only, Ollama over HTTP with native tool calling, default model `qwen3:4b` (`LEDGER_AGENT_MODEL` overrides it). `llm.py` is copied from week 05 rather than shared.
**Why:** Each week's folder must run on its own; a shared package would couple old weeks to new changes.
**Alternatives:** A shared `common/` package (breaks the "one folder, one project" rule).

## D3. Exit codes match earlier weeks (2026-11-23)

**Decision:** 0 pass, 1 fail, 2 usage error, 4 Ollama not ready, for both the CLI and quiz_model.
**Why:** The scripts in `results/` and the daily automation read these codes the same way every week.
**Alternatives:** argparse's default exit 2 only (already the same for usage errors).

## D4. The world is an in memory workspace of text files (2026-11-23)

**Decision:** `Workspace` holds `path -> text`, refuses absolute paths, `..`, empty segments and drive letters, caps a file at 20,000 chars, and logs every write. Starting files are copied per run.
**Why:** The task (release notes, config bump) is file editing, and checks over files are easy to state and to verify. In memory keeps tests hermetic and makes "escaping the workspace" a refused call instead of a risk.
**Alternatives:** A temp directory on disk (real paths and symlinks to reason about, nothing more to learn), a key value store (less natural for a model).

## D5. Checks are data with six kinds, validated before use (2026-11-23)

**Decision:** `Check(kind, path, value)` with kinds `exists`, `contains` (string or list, evidence names what is missing), `absent` (needs the file to exist, evidence gives the line), `regex` (multiline), `json_equals` (dotted key) and `max_lines`. `make_check` validates a dict and raises `ValueError`; `run_check` returns `ok` plus one line of evidence and never calls a model.
**Why:** Checks as data can be stored in the ledger, printed in reports and, on day 2, drafted by a model and validated by the host before they count. Evidence in one line is what the worker reads on a rejection, so it must say exactly what is wrong.
**Alternatives:** Python callables (cannot be drafted by a model or serialised), an LLM judge (the thing the research says to stop relying on), arbitrary code checks (an execution sandbox, out of scope).

## D6. The ledger has four statuses, and prompt only rules are visible (2026-11-23)

**Decision:** `open` (not checked yet, counts as failing), `met`, `failed`, `unenforced` (no check). Every `check_all` is one round and appends to each entry's history. A requirement without a check is never reported as met.
**Why:** The research finding is about rules that only live in prompts, so the ledger must show them instead of silently trusting them. Open counting as failing means a handoff can never be accepted before the checks ran.
**Alternatives:** Treat unchecked as met (exactly the bug this project is about), drop prompt only rules from the ledger (hides them).

## D7. First scenario: release notes plus a version bump (2026-11-23)

**Decision:** `release_notes` starts with `notes/fixes.txt` (three fix ids), `config.json` (`name`, `version` 1.3.2, `license`) and a README, and has 7 requirements: notes exist, name 1.4.0, list every fix id, no TODO, at most 20 lines, config version 1.4.0, config keeps `name`.
**Why:** It is a real chore that local models get subtly wrong: dropping one id, leaving a placeholder, or rewriting a JSON file and losing fields. R7 exists because "bump the version" invites a model to write `{"version": "1.4.0"}` and drop everything else.
**Alternatives:** A code change with unit tests as checks (needs code execution), a long document task (checks would be fuzzy).

## D8. The verdict is a fresh acceptance ledger on the final workspace (2026-11-23)

**Decision:** After the run, a new `Ledger` with the scenario's requirements checks the final files. `passed` needs end `accepted` and every acceptance check met; `false_accept` is end `accepted` with any acceptance check failing.
**Why:** The supervisor is the thing under test, so it cannot also be the judge (same reasoning as week 05 D3). On day 2 the supervisor's ledger may be drafted by the model and differ from the scenario's, which this keeps honest.
**Alternatives:** Reuse the supervisor's last round (would make prompt mode look clean because it never checks).

## D9. Same prompt in both modes; the worker is not told about the checks (2026-11-23)

**Decision:** The system prompt lists the brief and the requirement sentences and says to call finish when every requirement is met, identical in both modes. In ledger mode a failing finish returns the failing ids with rule text and evidence and the loop continues; after `max_rounds` check rounds the run ends `rejected`. Tool calls after an accepted finish in the same turn are not executed.
**Why:** The only variable between modes is whether the rules are enforced, which is the comparison the research makes. Telling the worker about checks would change its behaviour and confound the baseline.
**Alternatives:** Give the worker a `run_checks` tool (useful later, but then the model can skip it; noted for day 3 reviewers), unlimited rounds (a stubborn worker would loop until max_turns).

## D10. Scripted workers and controls with declared outcomes (2026-11-23)

**Decision:** `scripted.py` has a reference worker and 10 controls, each with an `Expect` (passed, end, rejections, false accept, refused, failing ids). A `FakeClient` replays the same replies regardless of the supervisor, so the sloppy and clobber scripts run unchanged in both modes: in prompt mode the first finish ends the run and the fixes are never reached.
**Why:** The same script under two supervisors isolates the supervisor. Declared outcomes make every control a test and a quiz_model check.
**Alternatives:** Reactive fake workers that parse the rejection (more code to trust, and the point is the gate, not the worker).

## D11. Turns and steps are counted separately (2026-11-23)

**Decision:** `turns` counts model calls (with `max_turns`, default 16), `steps` counts tool calls executed, and a turn with no tool call is answered with one nudge and costs a turn.
**Why:** Small local models often answer in text first; counting it as a turn bounds the run while `steps` stays comparable with `reference_steps` for the day 5 rubric.
**Alternatives:** Ending the run on the first text answer (punishes a harmless habit of small models).
