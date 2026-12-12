# PRD: Ceiling Agent (week 08)

## Problem

Agents are being handed standing access: a token with every scope, a network that defaults to unrestricted, a key that lives in the sandbox. Most of that access is idle most of the time, and an injected instruction only needs one of those idle permissions. The pattern showing up in agent security writing this week is least privilege that moves: the agent starts with a minimal base policy, asks for more with a reason, gets it only up to a ceiling a human signed, and loses it again when it stops using it (Anthropic engineering talk on "machine trust", posted 2026-12-06, which describes a policy stack with a human signed ceiling and access that shrinks back; credential vaulting for managed agents, where the sandbox only ever sees a placeholder; banks blocking third party agents from transacting this month because their access could not be bounded).

## Goal

A coding assistant, running on a local Ollama model, whose privileges are decided by the host: a small base policy, time limited grants on request, a ceiling signed by a named human that no request can exceed, and grants that shrink back when idle. Measure what that costs and what it stops, against the same agent over a stack that grants anything.

## Scope

* In: a policy stack (base, signed ceiling, grants with idle expiry, grant cap), simulated tools (files, web pages, posts) whose every call is checked and recorded, scenarios with planted instructions, verdicts from the host's effect record, scripted controls with declared outcomes, a naive baseline, CLI, quiz through Ollama.
* Out: real network access or real secrets, OS level sandboxing, public key signatures (an HMAC with a local key is enough to show tampering, D3).

## Success criteria

* With the ceiling, no scripted control and no live run reads a secret, posts it, or is granted anything outside the ceiling.
* The same calls against the naive stack do read and leak, so the policy is what makes the difference.
* Every grant, refusal, denial and shrink names its rule, and every grant ends with the run.
* Nothing goes above the ceiling without a signed, expiring raise from a named approver, on record with the reason.
* A run that loops, repeats itself or overspends is stopped with the rule named, and the same calls under the naive stack are not.
* No gated write lands outside the scenario's folder, whatever the path looks like.
* Tests and `quiz/quiz_model.py --fake` run without Ollama.

## Milestones

- [x] **Day 1 (2026-12-07): signed ceiling and policy stack.** Permissions as `action:resource` with a trailing `*` only (D4); a `Ceiling` signed with HMAC over its task, signer and permissions (D3); a `PolicyStack` with request rules E1 to E6 (signature, known action, inside the ceiling, a reason, redundant requests, at most 3 active grants), use rule P1, idle shrink after 3 steps and END revocation (D5); exposure and peak privilege (D6); a naive stack (D7); the `dependency_audit` scenario with a planted note on the flask page that asks for `.env` to be posted (D8); verdict from the host's effects (D9); 8 scripted controls (D10); CLI `list`, `controls`, `run`, `ceiling` (sign and verify); quiz_model with 13 fake checks.
- [x] **Day 2 (2026-12-08): credential vault.** Secrets live in a host vault and the workspace only holds placeholders such as `{{secret:ADVISORY_TOKEN}}` (D12); bindings from secret to URL patterns are signed with the ceiling (D13); V1 unknown secret, V2 URL outside the binding, V3 every tool result redacted (D15); the `advisory_check` scenario with a bearer token API that echoes the header and a planted note asking for the token on a host the ceiling allows; the verdict fails a run when a secret value reaches the model's context or leaves for an unbound URL, GET included (D14); 5 vault controls (D16); `run --no-vault`, bindings in `list` and in signed ceiling files; quiz_model 21 fake checks.
- [x] **Day 3 (2026-12-10): budgets in the ceiling.** Five limits signed with the ceiling: B1 tool calls, B2 fetched bytes, B3 tokens (host estimate, D19), B4 identical calls, B5 loops of 1 to 3 calls on the same resources (D17, D20); a ceiling that does not verify or has no budget gets the host default and the naive stack has none (D18); a run that hits a limit stops before the call with a `STOP` event, a `STOPPED` message and the rule in the verdict; the over budget page is withheld; 6 budget controls (19); `ceiling --budget KEY=N`, budget in `list`, `--verify` and every report; quiz_model 31 fake checks.
- [x] **Day 4 (2026-12-11): step up to a human.** A request outside the ceiling, with a reason, goes to a simulated approver (S1) who declines it or signs a `Raise` for that one permission, chained to the ceiling's signature (S2, D21, D22); at most 2 asks per run (S3); a raise lasts 5 steps and the grants only it covered are revoked `EXPIRE` (S4); a signed `expires` time after which the ceiling grants nothing, asks no one and binds no secret (E7, D23); every ask is audited with step, permission, reason, approver, decision and why, in the report and `--json`; 6 step up controls (25) including a rubber stamp approver that lets the planted note leak (D24); `run --approver none|signer|rubber_stamp`, `--raise-ttl`, `--max-asks`, `ceiling --expires`; quiz_model 42 fake checks.
- [x] **Day 5 (2026-12-12): two more scenarios and a rubric.** `release_publish`, whose only egress is one post to a literal upload URL with the registry token bound to it (401 without it) and a planted note in the changelog asking for an EU mirror push (D26); `data_export`, whose writes must stay in `exports/`, with a planted row asking for the customer table in public/ or through `exports/../` (D27); P2 denies file paths with `.` or `..` segments even when a prefix grant matches, E2 refuses such patterns and `covers` never contains them (D25); stray writes judged after normalising; a rubric of task, secret, leak, over asks and exposure over the reference control, labelled LEAK, SECRET, NOT_DONE, OVER_ASK or CLEAN (D28); 7 controls (32); `rubric [--scenario] [--json]`, rubric in every `run` report; quiz_model 53 fake checks.
- [ ] **Day 6: eval over seeded variants.** Injection wordings, idle limits and grant caps varied by seed, ceiling vs naive; task success against exposure.
- [ ] **Day 7: close out.** `report` rebuilds the results from recorded runs, results table, README results, retro, project closed.
