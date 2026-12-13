# TASK-6370: Fail closed while declared agent policies are unloaded or failed

**Feature**: FEAT-1009 — Consulta gobernada a agentes peer vía Roost
**Spec**: `sdd/specs/roost-governed-peer-consultation.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M
**Depends-on**: TASK-6369, TASK-6349
**Assigned-to**: unassigned
**Discovered-from**: `issue:bea03a81438e`
**Claim actor**: `agent:sdd-fix:02a9042b`

## Context

Repair the claimed issue under the owner-approved 2026-12-11 review amendment. Original completed
tasks describe the old policy shortcuts; the amendment supersedes those requirements. The feature
implementation at `41e0f0f56bd182c489dfb616fe7ca87647cca92b` is the verified source baseline.
Do not rerun or replace completed original tasks.

## Scope

**Ladder**: R5 · reuses existing M1/M4/M6/M7 implementations, PolicyEvaluator and Roost callbacks · est. 30 source LOC (repair amendment).

Record non-empty class/config and DB declarations before any evaluator, parsing or loading early exit. Track readiness independently per source, gate discovery and serving, and allow a successful retry to clear only that source failure. Do not add automatic startup replay or change HTTP access decisions.

**NOT in scope**: unrelated ledger issues, dependency updates, HTTP PBAC behavior, new modules,
cross-trust-domain transport, or changing the meaning of completed original-task evidence.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/registry/registry.py` | MODIFY | Repair issue:bea03a81438e |
| `packages/ai-parrot/src/parrot/roost/hosting.py` | MODIFY | Repair issue:bea03a81438e |
| `packages/ai-parrot/tests/registry/test_register_db_bot_policies.py` | MODIFY | Repair issue:bea03a81438e |
| `packages/ai-parrot/tests/roost/test_peer_policy_directory.py` | MODIFY | Repair issue:bea03a81438e |
| `packages/ai-parrot/tests/roost/test_hosting.py` | MODIFY | Repair issue:bea03a81438e |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
from parrot.auth.agent_guard import parse_bot_permissions, agent_access_allowed
from parrot.auth.models import PolicyRuleConfig
from parrot.registry.registry import AgentRegistry, BotConfig
from navigator_auth.abac.policies.evaluator import PolicyEvaluator, PolicyLoader
from parrot.auth.permission import build_principal_context
```

The imports above already occur in the feature implementation/tests or the installed declared
navigator-auth dependency. Keep third-party imports lazy where the existing guard does so.

### Existing Signatures to Use

- `_collect_and_register_policies(self, name: str, factory: type, bot_config: Optional[BotConfig]) -> None`: registry/registry.py:473. Currently returns before collecting rules if evaluator is None; conversion catches errors and skips entries.
- `register_db_bot_policies(self, name: str, permissions: dict | list | None) -> int`: registry/registry.py:564. Parse errors may raise ValueError; preserve that caller contract while recording a non-empty failed declaration first.
- `find_capability(..., viewer=None, enforce_agent_policy=False)` applies policy filtering at registry/registry.py:1759.
- `make_serve_guard(agent_name: str, registry: AgentRegistry) -> ServeGuard`, nested `guard(msg: RoostMessage) -> Optional[str]`: hosting.py:35,50.
- `PolicyEvaluator.load_policies` stages policies atomically, but successful registration of another source does not prove a failed declaration loaded. Track that state in the registry.
- `AgentRegistry.agent_policy_ready(name: str) -> bool` is the new method authorized by the approved review repair; it is not present at the verified feature HEAD.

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
      "path": "packages/ai-parrot/src/parrot/roost/hosting.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/registry/test_register_db_bot_policies.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/roost/test_peer_policy_directory.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/roost/test_hosting.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/registry/registry.py#AgentRegistry._collect_and_register_policies",
    "sym:packages/ai-parrot/src/parrot/registry/registry.py#AgentRegistry.register_db_bot_policies",
    "sym:packages/ai-parrot/src/parrot/registry/registry.py#AgentRegistry.find_capability",
    "sym:packages/ai-parrot/src/parrot/roost/hosting.py#make_serve_guard"
  ]
}
```

## Implementation Notes

The worker is not alone in this codebase. Preserve other agents' changes and completed task
state. Dependencies serialize overlapping files: TASK-6369 modifies registry/registry.py and test_peer_policy_directory.py; TASK-6349 modifies test_hosting.py and follows TASK-6348, which creates hosting.py. Serialize those writers.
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

Anchor `def _collect_and_register_policies(` at `packages/ai-parrot/src/parrot/registry/registry.py:473`; occurrences: 1, verified against the feature HEAD. Re-locate after dependency edits; do not overwrite their changes.

```python
    def agent_policy_ready(self, name: str) -> bool:
        """Whether every declared policy source for this agent loaded successfully.

        An agent with no declarations is ready. A successful load clears only its own
        source, so a failed class/config declaration cannot be masked by a DB load.
        """
        # FILL IN: read private per-source pending/failed state; R3.
```

**Why / bounded work**: Add private per-source pending/failed state alongside _agents_with_policy. Mark non-empty declarations and source unready before conversion or evaluator checks; do the same for DB permissions before parsing. Partial/skipped conversion remains unready and must not silently load a permissive subset. Clear a source failure only after complete successful registration of that source. Add the approved readiness method and make find_capability require readiness before agent_access_allowed, only when enforce_agent_policy=True. Preserve no-rule behavior and documented parse errors.

### `packages/ai-parrot/src/parrot/roost/hosting.py` (MODIFY)

Anchor `def guard(msg: RoostMessage) -> Optional[str]:` at `packages/ai-parrot/src/parrot/roost/hosting.py:50`; occurrences: 1, verified against the feature HEAD. Re-locate after dependency edits; do not overwrite their changes.

```python
    def guard(msg: RoostMessage) -> Optional[str]:
# FILL IN: implement the bounded change described below.
```

**Why / bounded work**: After resolving/validating authority, refuse with _NOT_AVAILABLE when registry.agent_policy_ready(agent_name) is false, before invoking the PDP guard. Preserve the fixed denial text and do not wake the agent.

### `packages/ai-parrot/tests/registry/test_register_db_bot_policies.py` (MODIFY)

Anchor `def test_registration_with_real_evaluator(source: str) -> None:` at `packages/ai-parrot/tests/registry/test_register_db_bot_policies.py:43`; occurrences: 1, verified against the feature HEAD. Re-locate after dependency edits; do not overwrite their changes.

```python
def test_registration_with_real_evaluator(source: str) -> None:
# FILL IN: implement the bounded change described below.
```

**Why / bounded work**: Extend the real-evaluator registration matrix for absent evaluator, malformed non-empty declarations, partial conversion, load exception and retry. Test independent source failures and successful other-source loads. Preserve the existing DB parse-error API and zero-rule cases.

### `packages/ai-parrot/tests/roost/test_peer_policy_directory.py` (MODIFY)

Anchor `def test_has_agent_policy_recorded_on_registration(tmp_path: Path) -> None:` at `packages/ai-parrot/tests/roost/test_peer_policy_directory.py:35`; occurrences: 1, verified against the feature HEAD. Re-locate after dependency edits; do not overwrite their changes.

```python
def test_has_agent_policy_recorded_on_registration(tmp_path: Path) -> None:
# FILL IN: implement the bounded change described below.
```

**Why / bounded work**: Reverse the obsolete failed-load-is-public assertions. Cover pre-setup declarations, successful retries, empty declarations, conversion failures and a permissive evaluator default or other allow policy that must not override unready state.

### `packages/ai-parrot/tests/roost/test_hosting.py` (MODIFY)

Anchor `async def test_wake_runs_as_caller() -> None:` at `packages/ai-parrot/tests/roost/test_hosting.py:73`; occurrences: 1, verified against the feature HEAD. Re-locate after dependency edits; do not overwrite their changes.

```python
async def test_wake_runs_as_caller() -> None:
# FILL IN: implement the bounded change described below.
```

**Why / bounded work**: Add serving-guard tests for unready declared policies with real registry state, including evaluator allow results and another source successfully loading. Assert refusal text and that a protected query never wakes its agent. Update registry doubles with explicit readiness rather than relying on MagicMock truthiness.

### FILL IN checklist

- [ ] Complete the bounded changes at each verified edit site, rechecking moved anchors after dependencies.
- [ ] Cover every acceptance case with meaningful assertions and preserve the original regression coverage.
- [ ] Leave no blueprint placeholders in implementation files; do not add a Delegation Contract without complete code.

## Acceptance Criteria

- [ ] **AC 1** — Non-empty class, config and DB declarations mark the agent restricted before setup, parsing and loading.
- [ ] **AC 2** — Missing evaluators, malformed/partial conversion and load failures deny discovery and serving even if check_access would allow.
- [ ] **AC 3** — A successful load for a different declaration source cannot erase an outstanding source failure; a successful retry of the failed source restores readiness.
- [ ] **AC 4** — No declarations remain public, failed DB parses retain the documented ValueError behavior, and HTTP behavior does not change.
- [ ] **AC 5** — Existing file-only policy enforcement remains intact and refusal details remain generic.

## Validation Commands

- `pytest packages/ai-parrot/tests/registry/test_register_db_bot_policies.py packages/ai-parrot/tests/roost/test_peer_policy_directory.py packages/ai-parrot/tests/roost/test_hosting.py -q`

## Test Specification

Use the existing test fixtures and verify the externally observable behavior described by each
acceptance criterion. Policy tests must separate declaration state, resource applicability and
caller authorization. Stub only failures that cannot be induced reliably with the real evaluator.

## Agent Instructions

Run the SDD worker implementation/review workflow, preserve the actor above, and do not close this
issue merely because the task was filed. Handoff is to `$sdd-done FEAT-1009`; closure requires the
verified task and changed-file evidence. Do not acknowledge critical issues automatically.

## Completion Note

- Task: TASK-6370
- Feature: roost-governed-peer-consultation
- Implementation SHA: 2a35e4d5d629e7e77c7553bd1237bf2f46af8162
- Closed at (UTC): 2026-12-11T23:15:29+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: kimi-k3 · Backend: nova · Model: us.moonshotai.kimi-k3 · Attempts: 2 · Duration: 453.7s · Tokens: 4115946/23622 |
