# TASK-6534: Preserve rejected attempts and mixed Git layers

**Feature**: FEAT-1039 - SDD Coder delivery recovery
**Spec**: `sdd/specs/sdd-coder-delivery-recovery.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6533
**Assigned-to**: unassigned

## Context

A rejected hotfix left no committed diff. The worker could not reconstruct reusable work from branch history. TASK-6533 supplies the contract digest and edits engine.py before capture.

## Scope

**Ladder**: R7 · reuses ExecutionEvidenceStore metadata, gap A in §6 · est. 210 LOC (M2 total, AC2–3, private snapshot and durable record)

Add the snapshot schema and optional TaskResult metadata. Persist an ownership hold before work starts, so interrupted runs remain identifiable. Capture native and MCP rejection paths including early returns, failed validation and undeclared leftovers under a per-attempt lock. Fail closed on partial capture and prevent retries or cleanup of held attempts immediately. Round-trip a binary rename, deletion, two versions of one file, ignored declared output and an untracked test. Inject storage failure and mutation between inventory reads. Include the M1 admission regression matrix.

**NOT in scope**: Changes outside the table, broadening sandbox access or bypassing fidelity.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py` | MODIFY | Engine lifecycle |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py` | MODIFY | Validated data |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/recovery.py` | CREATE | Private recovery state |
| `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_delivery_recovery.py` | CREATE | Regression scenarios |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

Source root packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/ (parrot.flows.dev_loop.sdd_coder). models.py:494 TaskResult. evidence.py:170 ExecutionEvidenceStore.put_artifact(self, execution_id: str, payload: BaseModel) -> EvidenceRef. SddCoderEngine._consolidate at engine.py:3267. Use pathlib.Path, __future__.annotations, pytest and .models.RecoverySnapshot (defined in this task).

### Existing Signatures to Use

models.py:494 TaskResult. evidence.py:170 ExecutionEvidenceStore.put_artifact(self, execution_id: str, payload: BaseModel) -> EvidenceRef. SddCoderEngine._consolidate at engine.py:3267.

### Does NOT Exist

A dirty flag and untracked names cannot recreate versioned file layers.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/recovery.py",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_delivery_recovery.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py#TaskResult",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/evidence.py#ExecutionEvidenceStore"
  ]
}
```

## Implementation Notes

Mark attempts held durably before first writes. On settlement inspect every unaccepted attempt, including early exits, interrupted validations and native deliveries. Any fidelity violation, changed delivery or uncertain inventory requires review. Only verified empty failures may use normal retries without review. Keep existing conflict protection independently.

## Implementation Blueprint

#### Interface Skeletons

```python
async def capture_attempt(attempt_uid: str) -> RecoverySnapshot:
    """Resolve owned idle work, persist immutable files and hashes, retain originals on any capture error."""
```

Engine method backed by recovery.py. Under an attempt lock, capture fork-to-HEAD, HEAD-to-index, index-to-working-tree and untracked content separately. Use NUL-safe paths, binary-safe data, modes, deletions and both sides of renames. Include declared ignored deliverables. Preserve distinct staged and unstaged bytes for the same path. Do not follow symlinks, read outside the root, archive credentials or indiscriminately copy ignored files. Mark excluded, unsafe, large or unreadable items explicitly and keep originals held. Store private blobs outside Git and worker-controlled paths with owner-only permissions. Use bounded streaming, atomic publication and digest verification. Recheck inventory before and after capture. Persist metadata via ExecutionEvidenceStore (verified: packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/evidence.py:170), keeping raw bytes out of MCP logs and published artifacts. On storage failure return recovery_capture_failed and retain work. Missing state is never permission to delete.

### Steps (in order)

1. Add the snapshot schema and optional TaskResult metadata. Persist an ownership hold before work starts, so interrupted runs remain identifiable.
2. Capture native and MCP rejection paths including early returns, failed validation and undeclared leftovers under a per-attempt lock. Fail closed on partial capture and prevent retries or cleanup of held attempts immediately.
3. Round-trip a binary rename, deletion, two versions of one file, ignored declared output and an untracked test. Inject storage failure and mutation between inventory reads. Include the M1 admission regression matrix.

### `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py` (MODIFY)

Anchor `async def cleanup(` (packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:3545). Occurrences: 1, verified with grep -Fc.

Add the snapshot schema and optional TaskResult metadata. Persist an ownership hold before work starts, so interrupted runs remain identifiable.

### `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py` (MODIFY)

Anchor `class TaskResult(BaseModel):` (packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py:494). Occurrences: 1, verified with grep -Fc.

Declare RecoverySnapshot and optional recovery_state, attempt_uid and snapshot_digest on TaskResult. Preserve original outcome.

### `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/recovery.py` (CREATE)

```python
"""Private, immutable recovery content for execution-owned deliveries."""
from __future__ import annotations

from .models import RecoverySnapshot

# FILL IN: private capture helpers used by SddCoderEngine.capture_attempt.
# Keep storage confined, stream layer bytes and publish only verified manifests.
```

Capture native and MCP rejection paths including early returns, failed validation and undeclared leftovers under a per-attempt lock. Fail closed on partial capture and prevent retries or cleanup of held attempts immediately.

### `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_delivery_recovery.py` (CREATE)

```python
"""Admission and lossless recovery regressions for FEAT-1039."""
from __future__ import annotations

from pathlib import Path

import pytest


@pytest.mark.asyncio
async def test_contract_admission(tmp_path: Path) -> None:
    """Reject prose targets before native or MCP reservation."""
    # FILL IN: exercise brief and feature dispatch with a counting dispatcher.


@pytest.mark.asyncio
async def test_snapshot_roundtrip(tmp_path: Path) -> None:
    """Recover staged and unstaged bytes separately after rejection."""
    # FILL IN: compare each Git layer against the original fixture.
```

Round-trip a binary rename, deletion, two versions of one file, ignored declared output and an untracked test. Inject storage failure and mutation between inventory reads. Include the M1 admission regression matrix.

### FILL IN checklist

- [ ] Verify all anchors against the dependency HEAD and complete the scoped edits.
- [ ] A zero-commit delivery is recoverable byte for byte. Failures retain originals without publishing private content.
- [ ] Remove all planning markers and record validation evidence.

## Acceptance Criteria

- [ ] A zero-commit delivery is recoverable byte for byte. Failures retain originals without publishing private content.
- [ ] Round-trip a binary rename, deletion, two versions of one file, ignored declared output and an untracked test. Inject storage failure and mutation between inventory reads. Include the M1 admission regression matrix.

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_delivery_recovery.py packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_plan_merge.py -q`

## Test Specification

test_snapshot_roundtrip — Reconstruct mixed Git layers byte-for-byte, including binary, deletion, rename and paths with spaces.

Round-trip a binary rename, deletion, two versions of one file, ignored declared output and an untracked test. Inject storage failure and mutation between inventory reads. Include the M1 admission regression matrix.

## Agent Instructions

Use the feature checkout and follow the approved spec. Verify dependencies in sdd/tasks/index/sdd-coder-delivery-recovery.json. Confirm anchors before editing. Run the listed checks, commit only declared changes and use parrot sdd task finalize with actual HEAD and evidence.

## Completion Note


- Task: TASK-6534
- Feature: sdd-coder-delivery-recovery
- Implementation SHA: 4e8f8a9be915d5b8b26d25b8bdde943caa8d2d72
- Closed at (UTC): 2026-12-16T17:58:03+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| deviation | test_engine_dispatch.py (outside file table) updated by orchestrator: banned-import test no longer expects retry. Second red task-tier validation may switch seat when snapshot captured (existing test). Brief dispatch admission not covered by a separate test. Residual ASYNC240 lint in recovery.py (2). |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 1 · Duration: 1005s · Tokens: n/a |
