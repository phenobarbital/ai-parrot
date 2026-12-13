# TASK-6372: Documentation and cleanup for repaired Roost policy enforcement

**Feature**: FEAT-1009 — Consulta gobernada a agentes peer vía Roost
**Spec**: `sdd/specs/roost-governed-peer-consultation.spec.md`
**Status**: done
**Priority**: low
**Estimated effort**: S
**Depends-on**: TASK-6371, TASK-6353
**Assigned-to**: unassigned
**Discovered-from**: `issue:7f010d616e7c`
**Claim actor**: `agent:sdd-fix:02a9042b`

## Context

Repair the claimed issue under the owner-approved 2026-12-11 review amendment. Original completed
tasks describe the old policy shortcuts; the amendment supersedes those requirements. The feature
implementation at `41e0f0f56bd182c489dfb616fe7ca87647cca92b` is the verified source baseline.
Do not rerun or replace completed original tasks.

## Scope

**Ladder**: R5 · reuses existing M1/M4/M6/M7 implementations, PolicyEvaluator and Roost callbacks · est. 30 source LOC (repair amendment).

Clear registry-owned policy records, add safe exception-class diagnostics and nested callback docstrings, and update the existing governed-peer-consultation wiki page. Preserve evaluator-owned policies and never log policy contents or exception messages.

**NOT in scope**: unrelated ledger issues, dependency updates, HTTP PBAC behavior, new modules,
cross-trust-domain transport, or changing the meaning of completed original-task evidence.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/registry/registry.py` | MODIFY | Repair issue:7f010d616e7c |
| `packages/ai-parrot/src/parrot/auth/agent_guard.py` | MODIFY | Repair issue:7f010d616e7c |
| `packages/ai-parrot/src/parrot/roost/hosting.py` | MODIFY | Repair issue:7f010d616e7c |
| `packages/ai-parrot/src/parrot/knowledge/ontology/peer_tools.py` | MODIFY | Repair issue:7f010d616e7c |
| `packages/ai-parrot/tests/auth/test_agent_access_by_identity.py` | MODIFY | Repair issue:7f010d616e7c |
| `packages/ai-parrot/tests/roost/test_peer_policy_directory.py` | MODIFY | Repair issue:7f010d616e7c |
| `wiki/mcp/roost/governed-peer-consultation.md` | MODIFY | Repair issue:7f010d616e7c |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
from parrot.auth.agent_guard import agent_access_allowed
from parrot.registry import AgentRegistry
from parrot.roost.hosting import make_serve_guard, make_bot_wake
from parrot.knowledge.ontology.peer_tools import peer_toolkit_factory
```

The imports above already occur in the feature implementation/tests or the installed declared
navigator-auth dependency. Keep third-party imports lazy where the existing guard does so.

### Existing Signatures to Use

- `AgentRegistry.clear_registry(self) -> None` currently clears _registered_agents only (registry/registry.py:1775).
- Guard evaluation exceptions currently log no exception class (agent_guard.py:223); a module logger already exists.
- Nested callbacks `guard` / `wake` in hosting.py:50,84 and `factory(request: ToolBuildRequest) -> PeerToolkit` in knowledge/ontology/peer_tools.py:26 have no docstrings.
- The wiki page's Gotchas section currently documents both fixed policy bypasses (wiki/mcp/roost/governed-peer-consultation.md:83); replace those with the approved behavior and the private index integration limit.
- Clearing registry-owned readiness/declaration state must not delete policies from the application's shared evaluator.

### Does NOT Exist

- No public `PolicyEvaluator.has_agent_policy` or public resource-policy lookup is available in
  the inspected dependency. Do not invent one or add a dependency.
- No automatic replay of pre-setup policy declarations exists or is required here.
- A missing `matched_policy` is not a reliable public-agent indicator.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/registry/registry.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/auth/agent_guard.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/roost/hosting.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/knowledge/ontology/peer_tools.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/auth/test_agent_access_by_identity.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/roost/test_peer_policy_directory.py",
      "action": "MODIFY"
    },
    {
      "path": "wiki/mcp/roost/governed-peer-consultation.md",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/registry/registry.py#AgentRegistry.clear_registry",
    "sym:packages/ai-parrot/src/parrot/auth/agent_guard.py#agent_access_allowed",
    "sym:packages/ai-parrot/src/parrot/roost/hosting.py#make_serve_guard",
    "sym:packages/ai-parrot/src/parrot/roost/hosting.py#make_bot_wake",
    "sym:packages/ai-parrot/src/parrot/knowledge/ontology/peer_tools.py#peer_toolkit_factory"
  ]
}
```

## Implementation Notes

The worker is not alone in this codebase. Preserve other agents' changes and completed task
state. Dependencies serialize overlapping files: TASK-6371 follows the guard/registry repair chain and modifies hosting.py; TASK-6353 creates the governed-peer-consultation wiki page updated here. This task clears new readiness state and documents the completed repairs.
Use the shared main-checkout venv read-only. Set `PYTHONPATH=packages/ai-parrot/src` when testing
inside the feature worktree. Store logs under the main checkout's `artifacts/logs/FEAT-1009/`.

## Implementation Blueprint

### Steps (in order)

1. Re-read the approved review amendment and the dependency changes; preserve already repaired behavior.
2. Extend the focused regression cases below; use the real evaluator where policy semantics matter.
3. Apply each bounded file change below; retain existing signatures except the explicitly approved readiness method.
4. Run this task's Validation Commands and format/lint changed Python files with black and ruff.
5. Commit implementation, then finalize this task with real completion evidence and its implementation HEAD.

### `packages/ai-parrot/src/parrot/registry/registry.py` (MODIFY)

Anchor `def clear_registry(self) -> None:` at `packages/ai-parrot/src/parrot/registry/registry.py:1775`; occurrences: 1, verified against the feature HEAD. Re-locate after dependency edits; do not overwrite their changes.

```python
    def clear_registry(self) -> None:
# FILL IN: implement the bounded change described below.
```

**Why / bounded work**: Clear _agents_with_policy and every private readiness/source-failure collection added by TASK-6370 alongside _registered_agents. Do not alter evaluator._index or erase file-defined application policies.

### `packages/ai-parrot/src/parrot/auth/agent_guard.py` (MODIFY)

Anchor `logger.warning("PBAC PEER DENY: bot=%s (policy evaluation failed)", bot_name)` at `packages/ai-parrot/src/parrot/auth/agent_guard.py:223`; occurrences: 1, verified against the feature HEAD. Re-locate after dependency edits; do not overwrite their changes.

```python
        logger.warning("PBAC PEER DENY: bot=%s (policy evaluation failed)", bot_name)
# FILL IN: implement the bounded change described below.
```

**Why / bounded work**: Bind the exception and log type(exc).__name__ only with the existing safe bot/user metadata. Apply the same rule to policy-discovery failures added by TASK-6369. Do not add exc_info or exception text; policy content may be sensitive.

### `packages/ai-parrot/src/parrot/roost/hosting.py` (MODIFY)

Anchor `def guard(msg: RoostMessage) -> Optional[str]:` at `packages/ai-parrot/src/parrot/roost/hosting.py:50`; occurrences: 1, verified against the feature HEAD. Re-locate after dependency edits; do not overwrite their changes.

```python
    def guard(msg: RoostMessage) -> Optional[str]:
# FILL IN: implement the bounded change described below.
```

**Why / bounded work**: Add Google-style docstrings to the nested guard and wake callbacks, preserving signatures and logic from previous repairs.

### `packages/ai-parrot/src/parrot/knowledge/ontology/peer_tools.py` (MODIFY)

Anchor `async def factory(request: ToolBuildRequest) -> PeerToolkit:` at `packages/ai-parrot/src/parrot/knowledge/ontology/peer_tools.py:26`; occurrences: 1, verified against the feature HEAD. Re-locate after dependency edits; do not overwrite their changes.

```python
    async def factory(request: ToolBuildRequest) -> PeerToolkit:
# FILL IN: implement the bounded change described below.
```

**Why / bounded work**: Add the missing nested factory docstring, including its scope derivation and SourceUnavailable behavior. Do not change runtime behavior.

### `packages/ai-parrot/tests/auth/test_agent_access_by_identity.py` (MODIFY)

Anchor `def test_no_policy_is_allowed() -> None:` at `packages/ai-parrot/tests/auth/test_agent_access_by_identity.py:36`; occurrences: 1, verified against the feature HEAD. Re-locate after dependency edits; do not overwrite their changes.

```python
def test_no_policy_is_allowed() -> None:
# FILL IN: implement the bounded change described below.
```

**Why / bounded work**: Add caplog coverage asserting a forced evaluation error includes its class but not its sensitive message or policy content.

### `packages/ai-parrot/tests/roost/test_peer_policy_directory.py` (MODIFY)

Anchor `def test_has_agent_policy_recorded_on_registration(tmp_path: Path) -> None:` at `packages/ai-parrot/tests/roost/test_peer_policy_directory.py:35`; occurrences: 1, verified against the feature HEAD. Re-locate after dependency edits; do not overwrite their changes.

```python
def test_has_agent_policy_recorded_on_registration(tmp_path: Path) -> None:
# FILL IN: implement the bounded change described below.
```

**Why / bounded work**: Test clearing both declaration and pending/failed state and re-registering the same name without stale restriction. Separately verify an evaluator-owned file policy still protects its agent after registry clearing.

### `wiki/mcp/roost/governed-peer-consultation.md` (MODIFY)

Anchor `## Gotchas` at `wiki/mcp/roost/governed-peer-consultation.md:83`; occurrences: 1, verified against the feature HEAD. Re-locate after dependency edits; do not overwrite their changes.

```markdown
## Gotchas
# FILL IN: implement the bounded change described below.
```

**Why / bounded work**: Update PBAC prerequisites and Gotchas for file-policy enforcement, fail-closed loading and caller attribution. Remove the two obsolete bypass warnings, document the private evaluator-index compatibility limit, and retain the other carrier/trust limitations. Follow sdd/templates/techwiki-page.md.

### FILL IN checklist

- [ ] Complete the bounded changes at each verified edit site, rechecking moved anchors after dependencies.
- [ ] Cover every acceptance case with meaningful assertions and preserve the original regression coverage.
- [ ] Leave no blueprint placeholders in implementation files; do not add a Delegation Contract without complete code.

## Acceptance Criteria

- [ ] **AC 1** — clear_registry resets all registry-owned declaration/readiness state without removing shared evaluator policies.
- [ ] **AC 2** — Evaluation and lookup failure logs contain the exception class but no exception message, policy contents or traceback.
- [ ] **AC 3** — Nested guard, wake and ontology factory callbacks have complete docstrings.
- [ ] **AC 4** — The existing wiki page accurately describes file policies, failed declarations and caller attribution, with no obsolete bypass claim.

## Validation Commands

- `pytest packages/ai-parrot/tests/auth/test_agent_access_by_identity.py packages/ai-parrot/tests/roost/test_peer_policy_directory.py -q`
- `parrot sdd techwiki check --spec sdd/specs/roost-governed-peer-consultation.spec.md --root .`

## Test Specification

Use the existing test fixtures and verify the externally observable behavior described by each
acceptance criterion. Policy tests must separate declaration state, resource applicability and
caller authorization. Stub only failures that cannot be induced reliably with the real evaluator.

## Agent Instructions

Run the SDD worker implementation/review workflow, preserve the actor above, and do not close this
issue merely because the task was filed. Handoff is to `$sdd-done FEAT-1009`; closure requires the
verified task and changed-file evidence. Do not acknowledge critical issues automatically.

## Completion Note

- Task: TASK-6372
- Feature: roost-governed-peer-consultation
- Implementation SHA: b7c04186350f0a2c21aff71fc1245a72f85f1926
- Closed at (UTC): 2026-12-11T23:26:34+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: 332.3s · Tokens: n/a |
