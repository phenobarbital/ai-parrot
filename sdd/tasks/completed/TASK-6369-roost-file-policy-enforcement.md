# TASK-6369: Enforce file-defined agent policies for Roost discovery and serving

**Feature**: FEAT-1009 — Consulta gobernada a agentes peer vía Roost
**Spec**: `sdd/specs/roost-governed-peer-consultation.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M
**Depends-on**: TASK-6351
**Assigned-to**: unassigned
**Discovered-from**: `issue:329fdc3d8486`
**Claim actor**: `agent:sdd-fix:02a9042b`

## Context

Repair the claimed issue under the owner-approved 2026-12-11 review amendment. Original completed
tasks describe the old policy shortcuts; the amendment supersedes those requirements. The feature
implementation at `41e0f0f56bd182c489dfb616fe7ca87647cca92b` is the verified source baseline.
Do not rerun or replace completed original tasks.

## Scope

**Ladder**: R5 · reuses existing M1/M4/M6/M7 implementations, PolicyEvaluator and Roost callbacks · est. 30 source LOC (repair amendment).

Replace the unconditional public shortcut with actual resource-policy discovery when the registry has no declared policy. Keep the existing guard signature and HTTP guard behavior. Cover file-only policies using the real evaluator in discovery, toolkit queries and direct serving.

**NOT in scope**: unrelated ledger issues, dependency updates, HTTP PBAC behavior, new modules,
cross-trust-domain transport, or changing the meaning of completed original-task evidence.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/auth/agent_guard.py` | MODIFY | Repair issue:329fdc3d8486 |
| `packages/ai-parrot/src/parrot/registry/registry.py` | MODIFY | Repair issue:329fdc3d8486 |
| `packages/ai-parrot/tests/auth/test_agent_access_by_identity.py` | MODIFY | Repair issue:329fdc3d8486 |
| `packages/ai-parrot/tests/roost/test_peer_policy_directory.py` | MODIFY | Repair issue:329fdc3d8486 |
| `packages/ai-parrot/tests/roost/test_peer_consultation_flow.py` | MODIFY | Repair issue:329fdc3d8486 |
| `packages/ai-parrot/tests/roost/test_hosting.py` | MODIFY | Cascade: serve-guard test double must declare `evaluator = None` (found at merge-tier) |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
from navigator_auth.abac.policies.resources import ResourceType
from navigator_auth.abac.policies.evaluator import PolicyEvaluator, PolicyLoader
from parrot.auth.agent_guard import PEER_ACTION, agent_access_allowed
from parrot.auth.permission import PermissionContext, build_principal_context
from parrot.registry import AgentRegistry
```

The imports above already occur in the feature implementation/tests or the installed declared
navigator-auth dependency. Keep third-party imports lazy where the existing guard does so.

### Existing Signatures to Use

- `agent_access_allowed(evaluator, bot_name, context, *, has_policy, action=PEER_ACTION) -> bool`: auth/agent_guard.py:179.
- `AgentRegistry.has_agent_policy(name: str) -> bool`: registry/registry.py:459; it records registry declarations, not the complete evaluator index.
- Installed navigator-auth `PolicyEvaluator._index` is a `PolicyIndex`; `all() -> list[ResourcePolicy]` returns loaded policies. `ResourcePolicy.covers_resource(resource_type, resource_name) -> bool` handles exact/wildcard name patterns. `covers_resource("*", name)` can inspect unqualified resource patterns. Verified in navigator_auth/abac/policies/evaluator.py:148, resource_policy.py:86 and resources.py:95.
- `PolicyLoader.load_from_file(path: Path)` / `PolicyEvaluator.load_from_file(path: Path)` load YAML into that same index; evaluator.py:176,372. `check_access` returns `allowed` but a missing `matched_policy` also occurs on engine errors: never use that field as proof of public access.
- The existing flow test `_registry` installs DB rules; add a separate file-only setup or parameterize it without silently retaining those DB rules.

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
      "path": "packages/ai-parrot/src/parrot/auth/agent_guard.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/registry/registry.py",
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
      "path": "packages/ai-parrot/tests/roost/test_peer_consultation_flow.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/auth/agent_guard.py#agent_access_allowed",
    "sym:packages/ai-parrot/src/parrot/registry/registry.py#AgentRegistry.has_agent_policy"
  ]
}
```

## Implementation Notes

The worker is not alone in this codebase. Preserve other agents' changes and completed task
state. Dependencies serialize overlapping files: Consumes the end-to-end fixture from TASK-6351; its dependency chain includes TASK-6345, which creates the guard and directory tests modified here.
Use the shared main-checkout venv read-only. Set `PYTHONPATH=packages/ai-parrot/src` when testing
inside the feature worktree. Store logs under the main checkout's `artifacts/logs/FEAT-1009/`.

## Implementation Blueprint

### Steps (in order)

1. Re-read the approved review amendment and the dependency changes; preserve already repaired behavior.
2. Extend the focused regression cases below; use the real evaluator where policy semantics matter.
3. Apply each bounded file change below; retain existing signatures except the explicitly approved readiness method.
4. Run this task's Validation Commands and format/lint changed Python files with black and ruff.
5. Commit implementation, then finalize this task with real completion evidence and its implementation HEAD.

### `packages/ai-parrot/src/parrot/auth/agent_guard.py` (MODIFY)

Anchor `def agent_access_allowed(` at `packages/ai-parrot/src/parrot/auth/agent_guard.py:179`; occurrences: 1, verified against the feature HEAD. Re-locate after dependency edits; do not overwrite their changes.

```python
def _has_agent_resource_policy(evaluator: object, bot_name: str) -> bool:
    """Detect loaded agent resource policies; propagate lookup errors to the fail-closed guard."""
    # FILL IN: inspect the verified index and covers_resource API; R1/R2.
    # Do not call check_access to infer whether a resource policy exists.
```

**Why / bounded work**: Add a private resource-policy lookup beside the guard, using the installed evaluator index behind one documented integration seam. If has_policy is false and an evaluator exists, inspect all resource policies before returning public access. A matching agent resource (including agent:* and unqualified wildcard resources supported by the PDP) makes the agent protected regardless of the current subject match; use normal check_access for the decision. Missing/invalid index or inspection exceptions deny, never silently allow. No evaluator plus no declaration stays public. Keep declared-policy callers compatible with the existing evaluator test double. Do not change enforce_agent_access.

### `packages/ai-parrot/src/parrot/registry/registry.py` (MODIFY)

Anchor `def has_agent_policy(self, name: str) -> bool:` at `packages/ai-parrot/src/parrot/registry/registry.py:459`; occurrences: 1, verified against the feature HEAD. Re-locate after dependency edits; do not overwrite their changes.

```python
    def has_agent_policy(self, name: str) -> bool:
# FILL IN: implement the bounded change described below.
```

**Why / bounded work**: Clarify the declaration-record contract: False is not evidence that the evaluator has no file policy; agent_access_allowed performs that additional lookup. Leave declaration timing/readiness implementation to TASK-6370.

### `packages/ai-parrot/tests/auth/test_agent_access_by_identity.py` (MODIFY)

Anchor `def test_no_policy_is_allowed() -> None:` at `packages/ai-parrot/tests/auth/test_agent_access_by_identity.py:36`; occurrences: 1, verified against the feature HEAD. Re-locate after dependency edits; do not overwrite their changes.

```python
def test_no_policy_is_allowed() -> None:
# FILL IN: implement the bounded change described below.
```

**Why / bounded work**: Replace the uninspectable FakeEvaluator public-path expectation with a real empty evaluator or an explicit empty index. Add cases for file-only allow/deny, absent identity, exact/wildcard/non-agent resources and index lookup errors. Existing has_policy=True fake-evaluator tests remain meaningful.

### `packages/ai-parrot/tests/roost/test_peer_policy_directory.py` (MODIFY)

Anchor `def test_has_agent_policy_recorded_on_registration(tmp_path: Path) -> None:` at `packages/ai-parrot/tests/roost/test_peer_policy_directory.py:35`; occurrences: 1, verified against the feature HEAD. Re-locate after dependency edits; do not overwrite their changes.

```python
def test_has_agent_policy_recorded_on_registration(tmp_path: Path) -> None:
# FILL IN: implement the bounded change described below.
```

**Why / bounded work**: Add real-PDP file-only discovery cases with a temporary YAML file, no registry policy declaration, authorized and unauthorized identities, and a public peer consuming the remaining limit slot. Keep loading-failure assertions for TASK-6370 to update.

### `packages/ai-parrot/tests/roost/test_peer_consultation_flow.py` (MODIFY)

Anchor `async def test_workday_agent_hidden_and_refused_without_role(tmp_path: Path) -> None:` at `packages/ai-parrot/tests/roost/test_peer_consultation_flow.py:97`; occurrences: 1, verified against the feature HEAD. Re-locate after dependency edits; do not overwrite their changes.

```python
async def test_workday_agent_hidden_and_refused_without_role(tmp_path: Path) -> None:
# FILL IN: implement the bounded change described below.
```

**Why / bounded work**: Exercise find_peers, ask_peer and direct endpoint.query with file-only policies. Assert denied users cannot trigger the wake, authorized users can, and denied/unknown peer responses remain indistinguishable. Include explicit deny overriding an allow and a wildcard agent resource.

### FILL IN checklist

- [ ] Complete the bounded changes at each verified edit site, rechecking moved anchors after dependencies.
- [ ] Cover every acceptance case with meaningful assertions and preserve the original regression coverage.
- [ ] Leave no blueprint placeholders in implementation files; do not add a Delegation Contract without complete code.

## Acceptance Criteria

- [ ] **AC 1** — File-only exact and wildcard agent policies are enforced for directory lookup, ask_peer and direct query; denied users never wake the peer.
- [ ] **AC 2** — Authorized users still reach the peer; real empty-policy evaluators and absent evaluators with no declaration preserve public agents.
- [ ] **AC 3** — A failed subject match is not mistaken for no policy; explicit denies and missing identity deny.
- [ ] **AC 4** — Policy inspection errors fail closed and caller responses reveal no policy or agent-existence details.
- [ ] **AC 5** — Existing HTTP authorization behavior and public guard signature remain unchanged.

## Validation Commands

- `pytest packages/ai-parrot/tests/auth/test_agent_access_by_identity.py packages/ai-parrot/tests/roost/test_peer_policy_directory.py packages/ai-parrot/tests/roost/test_peer_consultation_flow.py -q`

## Test Specification

Use the existing test fixtures and verify the externally observable behavior described by each
acceptance criterion. Policy tests must separate declaration state, resource applicability and
caller authorization. Stub only failures that cannot be induced reliably with the real evaluator.

## Agent Instructions

Run the SDD worker implementation/review workflow, preserve the actor above, and do not close this
issue merely because the task was filed. Handoff is to `$sdd-done FEAT-1009`; closure requires the
verified task and changed-file evidence. Do not acknowledge critical issues automatically.

## Completion Note

- Task: TASK-6369
- Feature: roost-governed-peer-consultation
- Implementation SHA: 2dfeaa6c0c3467a9d0fd1c83ce942b0bb71a33e9
- Closed at (UTC): 2026-12-11T23:05:07+00:00
- Fix commits: 2dfeaa6c0c3467a9d0fd1c83ce942b0bb71a33e9

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| seat_summary | Seat: kimi-k3 · Backend: nova · Model: us.moonshotai.kimi-k3 · Attempts: 1 · Duration: 279.8s · Tokens: 2312844/13516 |
