# TASK-6353: Documentation — wiki/mcp/roost/governed-peer-consultation.md

**Feature**: FEAT-1009 — Consulta gobernada a agentes peer vía Roost
**Spec**: `sdd/specs/roost-governed-peer-consultation.spec.md`
**Status**: done
**Priority**: low
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6349, TASK-6350, TASK-6352
**Assigned-to**: unassigned

---

## Context

Spec `docs.policy: required` (§10, AC 12). One new techwiki page documents how a bot mounts its
Roost endpoint, the two read-only tools, the double key with the Workday example, the `Roost`
factory for `OntologyAgent`, the one-trust-domain scope and the two known shortcuts. It depends on
every task that creates a documented symbol (hosting via TASK-6349's dependency on TASK-6348).

---

## Scope

**Ladder**: R7 · reuses `wiki/mcp/roost/README.md` (existing Roost section) · est. 0 LOC (documentation)

- Create `wiki/mcp/roost/governed-peer-consultation.md` from `sdd/templates/techwiki-page.md`.
- Document the shipped behaviour only — read the merged code of TASK-6345…6352, not just the spec.

**NOT in scope**: editing `wiki/mcp/roost/README.md` or other pages (not listed in spec §10); code changes.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `wiki/mcp/roost/governed-peer-consultation.md` | CREATE | techwiki page for FEAT-1009 |

---

## Codebase Contract (Anti-Hallucination)

> The page documents symbols created by the dependency tasks; verify each one exists in the feature
> branch before naming it.

### Verified Imports
```python
from parrot.bots.mixins.roost import RoostPeerMixin                       # TASK-6349
from parrot.roost.hosting import build_bot_endpoint, make_bot_wake, make_serve_guard, current_roost_hops  # TASK-6348
from parrot.roost.peers import PeerToolkit, PeerMatch                     # TASK-6350
from parrot.knowledge.ontology.peer_tools import peer_toolkit_factory, PEER_SCOPE_KEY   # TASK-6352
from parrot.auth.agent_guard import agent_access_allowed, PEER_ACTION     # TASK-6345
from parrot.bots.ontology import OntologyAgent                            # bots/ontology.py:45
```

### Existing Signatures to Use
```text
sdd/templates/techwiki-page.md — frontmatter (title, summary) + sections: Purpose, Public API (ref:<module> links),
  Configuration & Parameters, Usage Examples, Gotchas, Related.
wiki/mcp/roost/README.md — existing Roost overview (link to it from Related).
Spec api_modules (frontmatter `docs.api_modules`): parrot.roost.hosting, parrot.roost.peers,
  parrot.knowledge.ontology.peer_tools — the Public API links use `ref:<module>`.
```

### Does NOT Exist
- ~~`wiki/mcp/roost/governed-peer-consultation.md`~~ — created by this task.
- ~~a `peers:` / `delegates:` YAML section~~ — deferred; the YAML uses `group: peers` + `{toolkit: Roost, method: ...}` grants.
- ~~REMOTE (cross-trust-domain) peers~~ — never offered; do not document them as supported.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "wiki/mcp/roost/governed-peer-consultation.md", "action": "CREATE"}
  ],
  "contract_symbols": []
}
```

---

## Implementation Notes

### Key Constraints
- Use the techwiki template's sections and frontmatter; `ref:` targets are the defining modules.
- Content checklist (spec §10): mixin + `roost_carriers()`; `find_peers` / `ask_peer` and their result
  shapes (`unavailable` is uniform); caller key (Roost grant + `scope["peers"]` patterns) and target key
  (PBAC `agent:chat` on `agent:<name>`, evaluated at discovery and at serving; no policy = visible;
  policy + missing identity/evaluator error = denied); the Workday YAML/PBAC example from spec §2;
  the `Roost` factory snippet from spec §2 "New Public Interfaces"; scope = in-process, same host,
  network; Known Shortcuts (policy-file policies not recorded; one process-wide in-process carrier).
- Gotchas: identity is unsigned (one trust domain); peer answers are untrusted tool output; the
  evaluator caches by user (role changes after the TTL).
- Write in English (wiki convention).

---

## Implementation Blueprint

### Steps (in order)
1. Copy `sdd/templates/techwiki-page.md` to the target path — *why*: the check validates its structure.
2. Fill every section from the merged code — *why*: AC 12 documents shipped behaviour.
3. Run `parrot sdd techwiki check` and fix every finding.

### `wiki/mcp/roost/governed-peer-consultation.md` (CREATE)
```markdown
---
title: Governed peer consultation over Roost
summary: Find and ask other agents of the same trust domain, gated by the caller's grant and the target agent's PBAC policy.
---

# Governed peer consultation over Roost

## Purpose

<!-- FILL IN: what the feature does (FEAT-1009), when to use it instead of AgentTool / A2A, the double key -->

## Public API

- [`RoostPeerMixin`](ref:parrot.bots.mixins.roost) — opt-in endpoint tied to the bot lifecycle
- [`build_bot_endpoint`](ref:parrot.roost.hosting) — endpoint from the registry advert, serving guard, caller-identity wake
- [`PeerToolkit`](ref:parrot.roost.peers) — read-only `find_peers` / `ask_peer`
- [`peer_toolkit_factory`](ref:parrot.knowledge.ontology.peer_tools) — the `Roost` factory for `OntologyAgent`

## Configuration & Parameters

<!-- FILL IN: RoostAgentConfig advert + grant, enable_roost / roost_wake_timeout / roost_carriers(),
     PeerToolkit(allowed_peers, timeout), GraphPolicy.scope["peers"], PBAC rule {"action": "agent:chat", "roles": [...]} -->

## Usage Examples

<!-- FILL IN: HRConsultingAgent(RoostPeerMixin, OntologyAgent) with the Roost factory; the YAML operation
     granting find_peers/ask_peer; the Workday policy -->

## Gotchas

<!-- FILL IN: one trust domain / unsigned identity; uniform "unavailable"; untrusted answers; known shortcuts; evaluator cache -->

## Related

- [Roost — local inter-agent sub-protocol](README.md) — the protocol this builds on
- [Roost carriers](carriers.md) — in-process, same-host and network transports
```

### FILL IN checklist
- [ ] every `<!-- FILL IN -->` section, from the merged code; bounded by spec §10 and AC 12
- [ ] confirm the `ref:` module for `RoostPeerMixin` resolves (it is not in the spec's `api_modules`; if the check rejects it, link the class name without `ref:` and say why in the Completion Note)

---

## Acceptance Criteria

- [ ] AC 12 — `wiki/mcp/roost/governed-peer-consultation.md` exists and `parrot sdd techwiki check` passes.
- [ ] Every documented symbol exists in the feature branch; no deferred capability is presented as shipped.

## Validation Commands

- `parrot sdd techwiki check --spec sdd/specs/roost-governed-peer-consultation.spec.md --root .`

---

## Test Specification

Documentation only — the techwiki check above is the test.

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug roost-governed-peer-consultation --feature-id FEAT-1009`)
2. **Read the spec** at the path listed above for full context
3. **Check dependencies** — every `Depends-on` task must be `"done"` in the
   per-spec index `sdd/tasks/index/roost-governed-peer-consultation.json`
4. **Verify the Codebase Contract** — before writing ANY code:
   - Confirm every import in "Verified Imports" still exists (`grep` or `read` the source)
   - Confirm every class/method in "Existing Signatures" still has the listed attributes
   - If anything has changed, update the contract FIRST, then implement
   - **NEVER** reference an import, attribute, or method not in the contract without verifying it exists
5. **Update status** in `sdd/tasks/index/roost-governed-peer-consultation.json` → `"in-progress"`
   (set `started_at`) and commit only that index file
6. **Implement** — start from the Implementation Blueprint blocks, complete every
   `# FILL IN:` marker, and never change a signature or path the blueprint fixes
7. **Verify** all acceptance criteria are met — run the Validation Commands
8. **Commit the code** — stage only the files this task lists (never `git add .` / `-A`)
9. **Close the task** with `parrot sdd task close TASK-6353 roost-governed-peer-consultation verified`
   — it moves this file to `sdd/tasks/completed/` and marks it `"done"` in the
   index; never move or copy the file by hand
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note


- Task: TASK-6353
- Feature: roost-governed-peer-consultation
- Implementation SHA: 15b7bf8d8a428b9e83a2abed822e7e0c01c74e6a
- Closed at (UTC): 2026-12-11T16:38:30+00:00
- Fix commits: 15b7bf8d8a428b9e83a2abed822e7e0c01c74e6a

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| seat_summary | Seat: qwen · Backend: nova · Model: qwen.qwen3-coder-next · Attempts: 1 · Duration: 58.7s · Tokens: 694791/3395 · Feedback: coder-feedback:2245c60de1548008bb25a999 (carrier names and policy format corrected in 15b7bf8d8a; techwiki check ok) |
