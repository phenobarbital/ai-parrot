# TASK-6717: Mount auth SDK from BotManager setup

**Feature**: FEAT-1069 — Standalone HTML authentication SDK and federated device login
**Spec**: `sdd/specs/standalone-html-auth-sdk.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S
**Depends-on**: TASK-6716
**Assigned-to**: unassigned

---

## Context

Implements module M4 of the approved specification. Mount auth SDK from BotManager setup contributes to the single SDK and native login. Read the spec's full §2 protocol contracts and §3 M4 skeleton; ten upstream findings are in sdd/state/FEAT-1067.

## Scope

**Ladder**: R7 · reuses Vite build, dist/* wheel data, startup helper verified: packages/ai-parrot-server/src/parrot/server/ui/serving.py:98. Does NOT Exist setup_auth_sdk (query: rg setup_auth_sdk packages/ai-parrot-server/src) · est. ~180 LOC for M4 total (task owns the subset below).

- Isolate change to high-impact BotManager.setup; import from declared serving module and call once beside existing SPA mount.
- Keep both independent SDK mounts and exact routes, before AuthHandler startup.

**NOT in scope**: other modules, external provider server internals, AgentTalk widget implementation or any undeclared file.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/src/parrot/manager/manager.py` | MODIFY | Register SDK before SPA/auth startup through existing setup site |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

- `from ..server.ui.serving import setup_auth_sdk` — `packages/ai-parrot-server/src/parrot/manager/manager.py`; dependency/new-file import specified in §3, verify export once dependency is applied.

### Existing Signatures to Use

- `packages/ai-parrot-server/src/parrot/manager/manager.py:2803` — BotManager.setup method. Verified line: `def setup(`.
- `packages/ai-parrot-server/src/parrot/manager/manager.py:3193` — existing setup_admin_ui(self.app) call. Verified line: `setup_admin_ui(self.app)`.
- `packages/ai-parrot-server/src/parrot/manager/manager.py:3193` — existing edit anchor `setup_admin_ui(self.app)`. Exact full-line occurrence count 1.

### Does NOT Exist

- The M4 remainder is absent on reviewed base: setup_auth_sdk (query: rg setup_auth_sdk packages/ai-parrot-server/src)
- No independent AI-Parrot token relay, private upstream credential API or automatic elevated device session is declared. Do not invent them.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot-server/src/parrot/manager/manager.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-server/src/parrot/manager/manager.py#BotManager.setup"
  ]
}
```

## Implementation Notes

- Follow the verified upstream source and project conventions (Svelte 5, strict TypeScript, aiohttp, navconfig, black/ruff for Python). No new dependencies except the specified navigator-auth lower bound update.
- The source/typed recovery is the reference, generated bundles and local saved examples are inputs. Do not overwrite them.

## Implementation Blueprint

### Steps (in order)
1. Isolate change to high-impact BotManager.setup; import from declared serving module and call once beside existing SPA mount. — this implements the bounded contract in §2 and M4.
2. Keep both independent SDK mounts and exact routes, before AuthHandler startup. — this implements the bounded contract in §2 and M4.

### `packages/ai-parrot-server/src/parrot/manager/manager.py` (MODIFY)
Anchor: `setup_admin_ui(self.app)` — `packages/ai-parrot-server/src/parrot/manager/manager.py:3193`; exact full-line occurrences: 1 (verified grep -cxF). Recheck before writing.
```python
from ..server.ui.serving import setup_auth_sdk
# In BotManager.setup at existing setup_admin_ui(self.app) site:
setup_auth_sdk(self.app)
setup_admin_ui(self.app)
# FILL IN: preserve sibling FEAT-1068 SDK mount and manager's other routing behavior.
```
**Why this shape**: Register SDK before SPA/auth startup through existing setup site. Preserve the exact contract in §2 and M4; implement only the marked logic and its tests.

### FILL IN checklist

- [ ] `packages/ai-parrot-server/src/parrot/manager/manager.py` — complete register sdk before spa/auth startup through existing setup site, bounded by the criteria below; verify fresh anchors.

## Acceptance Criteria

- [ ] AC6 manager setup mounts SDK independently of admin/SPA; existing real-entrypoint ordering test passes. Also run the dependency’s test_auth_sdk_asset_and_config after it lands; actual manager integration is exercised by TASK-6723.
- [ ] All declared targeted validation passes; project lint/format appropriate to changed language; no unfinished implementation markers.

## Validation Commands

- `pytest packages/ai-parrot-server/tests/test_admin_ui_serving.py::TestMountedDist::test_survives_real_entrypoint_ordering -q`

## Test Specification

- AC6 manager setup mounts SDK independently of admin/SPA; existing real-entrypoint ordering test passes. Also run the dependency’s test_auth_sdk_asset_and_config after it lands; actual manager integration is exercised by TASK-6723.
- Use isolated fake responses and deterministic clocks; do not make real LLM or Microsoft calls in unit/fixture tests.

## Agent Instructions

- Use the feature worktree, reverify contracts, read approved spec, ensure dependencies are done, and write only the declared paths. Preserve other task edits and existing sibling SDK work.
- Run targeted validation; save logs under artifacts/logs as configured. Commit only task implementation files, then use parrot sdd task finalize with actual completion evidence.

## Completion Note


- Task: TASK-6717
- Feature: standalone-html-auth-sdk
- Implementation SHA: f947618d3a784364bdb3e810049dfbd62b520588
- Closed at (UTC): 2026-12-21T23:49:43+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 2 |
| fix_commits | 0 |
| recovery_note | Attempts 1 and 2 were held: the task named a test node without its class, so pytest exited 4. Contract fixed; a2 adopted, a1 discarded. |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 3 · Duration: 483s · Tokens: n/a |
| validation_note | Task tier green. Merge tier FAIL only for the two e2e scenarios TASK-6723 creates. |
