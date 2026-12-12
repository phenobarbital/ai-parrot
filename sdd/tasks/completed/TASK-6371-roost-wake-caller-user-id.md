# TASK-6371: Attribute Roost wake turns to the caller user ID

**Feature**: FEAT-1009 — Consulta gobernada a agentes peer vía Roost
**Spec**: `sdd/specs/roost-governed-peer-consultation.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S
**Depends-on**: TASK-6370
**Assigned-to**: unassigned
**Discovered-from**: `issue:e6f25c846a24`
**Claim actor**: `agent:sdd-fix:02a9042b`

## Context

Repair the claimed issue under the owner-approved 2026-12-11 review amendment. Original completed
tasks describe the old policy shortcuts; the amendment supersedes those requirements. The feature
implementation at `41e0f0f56bd182c489dfb616fe7ca87647cca92b` is the verified source baseline.
Do not rerun or replace completed original tasks.

## Scope

**Ladder**: R5 · reuses existing M1/M4/M6/M7 implementations, PolicyEvaluator and Roost callbacks · est. 30 source LOC (repair amendment).

Pass the resolved PermissionContext session user_id to agent.ask, keep permission_context and scoped identity binding, and retain existing persistence defaults. Do not choose a new conversation/session policy or disable persistence.

**NOT in scope**: unrelated ledger issues, dependency updates, HTTP PBAC behavior, new modules,
cross-trust-domain transport, or changing the meaning of completed original-task evidence.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/roost/hosting.py` | MODIFY | Repair issue:e6f25c846a24 |
| `packages/ai-parrot/tests/roost/test_hosting.py` | MODIFY | Repair issue:e6f25c846a24 |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
from parrot.auth.permission import PermissionContext, build_principal_context
from parrot.roost.hosting import make_bot_wake
from parrot.auth.context import _pctx_var
```

The imports above already occur in the feature implementation/tests or the installed declared
navigator-auth dependency. Keep third-party imports lazy where the existing guard does so.

### Existing Signatures to Use

- `make_bot_wake(agent: AbstractBot, *, timeout: float = 60.0) -> WakeCallback`: hosting.py:66.
- Nested `wake(msg: RoostMessage, dispatch: Dispatch) -> Optional[RoostMessage]`: hosting.py:84.
- `BaseBot.ask(..., user_id: Optional[str] = None, permission_context: Optional[Any] = None, ..., persist_turn: bool = True)` is verified at bots/base.py:1404-1428.
- `PermissionContext.session.user_id` supplies the resolved caller, not msg.sender.name or the endpoint's boot identity. Preserve _pctx_var and current_roost_hops cleanup in finally.
- Existing unit doubles in test_hosting.py:81,120 accept only prompt and permission_context and must accept/assert the new keyword.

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
      "path": "packages/ai-parrot/src/parrot/roost/hosting.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/roost/test_hosting.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/roost/hosting.py#make_bot_wake",
    "sym:packages/ai-parrot/src/parrot/auth/permission.py#PermissionContext"
  ]
}
```

## Implementation Notes

The worker is not alone in this codebase. Preserve other agents' changes and completed task
state. Dependencies serialize overlapping files: TASK-6370 modifies hosting.py and test_hosting.py; this task changes the wake call and identity assertions in those same files.
Use the shared main-checkout venv read-only. Set `PYTHONPATH=packages/ai-parrot/src` when testing
inside the feature worktree. Store logs under the main checkout's `artifacts/logs/FEAT-1009/`.

## Implementation Blueprint

### Steps (in order)

1. Re-read the approved review amendment and the dependency changes; preserve already repaired behavior.
2. Extend the focused regression cases below; use the real evaluator where policy semantics matter.
3. Apply each bounded file change below; retain existing signatures except the explicitly approved readiness method.
4. Run this task's Validation Commands and format/lint changed Python files with black and ruff.
5. Commit implementation, then finalize this task with real completion evidence and its implementation HEAD.

### `packages/ai-parrot/src/parrot/roost/hosting.py` (MODIFY)

Anchor `response = await asyncio.wait_for(agent.ask(prompt, permission_context=authority), turn_timeout)` at `packages/ai-parrot/src/parrot/roost/hosting.py:96`; occurrences: 1, verified against the feature HEAD. Re-locate after dependency edits; do not overwrite their changes.

```python
            ask_kwargs = {"permission_context": authority}
            if isinstance(authority, PermissionContext):
                ask_kwargs["user_id"] = authority.session.user_id
            response = await asyncio.wait_for(agent.ask(prompt, **ask_kwargs), turn_timeout)
```

**Why / bounded work**: Build ask kwargs with permission_context=authority and add user_id=authority.session.user_id only for a valid PermissionContext. Pass them to the existing asyncio.wait_for call. Keep existing unguarded callback behavior for missing/opaque authority, typed timeout/failure replies, persistence defaults and finally cleanup. Update the outer docstring to explain attribution.

### `packages/ai-parrot/tests/roost/test_hosting.py` (MODIFY)

Anchor `async def test_wake_runs_as_caller() -> None:` at `packages/ai-parrot/tests/roost/test_hosting.py:73`; occurrences: 1, verified against the feature HEAD. Re-locate after dependency edits; do not overwrite their changes.

```python
async def test_wake_runs_as_caller() -> None:
# FILL IN: implement the bounded change described below.
```

**Why / bounded work**: Adjust wrapped async call signatures, assert caller user_id and permission_context together, and keep the different boot identity test. Verify ContextVar restoration on success, error, timeout and cancellation; no persist_turn override. Preserve legacy missing-authority callback behavior separately from the serving guard.

### FILL IN checklist

- [ ] Complete the bounded changes at each verified edit site, rechecking moved anchors after dependencies.
- [ ] Cover every acceptance case with meaningful assertions and preserve the original regression coverage.
- [ ] Leave no blueprint placeholders in implementation files; do not add a Delegation Contract without complete code.

## Acceptance Criteria

- [ ] **AC 1** — A valid caller PermissionContext results in agent.ask(user_id=caller.session.user_id, permission_context=caller).
- [ ] **AC 2** — The endpoint boot user and sender agent name are never used as the user ID.
- [ ] **AC 3** — No persist_turn override is introduced, and missing/opaque authority does not cause a new AttributeError in unguarded callback use.
- [ ] **AC 4** — Timeout/failure reply behavior and ContextVar restoration remain correct, including cancellation.

## Validation Commands

- `pytest packages/ai-parrot/tests/roost/test_hosting.py -q`

## Test Specification

Use the existing test fixtures and verify the externally observable behavior described by each
acceptance criterion. Policy tests must separate declaration state, resource applicability and
caller authorization. Stub only failures that cannot be induced reliably with the real evaluator.

## Agent Instructions

Run the SDD worker implementation/review workflow, preserve the actor above, and do not close this
issue merely because the task was filed. Handoff is to `$sdd-done FEAT-1009`; closure requires the
verified task and changed-file evidence. Do not acknowledge critical issues automatically.

## Completion Note

- Task: TASK-6371
- Feature: roost-governed-peer-consultation
- Implementation SHA: 5115c1872759aa6c28c4255ecb3405814a088c2c
- Closed at (UTC): 2026-12-11T23:18:39+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: kimi-k3 · Backend: nova · Model: us.moonshotai.kimi-k3 · Attempts: 1 · Duration: 108.4s · Tokens: 448408/5509 |
