# TASK-5939: Prevent failed dream groups starving fresh work

**Feature**: FEAT-944 — Dream runner fixes
**Spec**: `sdd/specs/dream-runner-fixes.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M
**Depends-on**: TASK-5938
**Assigned-to**: agent:sdd-fix:794d88fb
**Discovered-from**: `issue:c20d53e0508c`

## Context

Resolve the claimed ledger issue using spec module M2. The full spec defines the
metadata contract, failure behavior, test cases and concurrency boundary.

## Scope

Persist UTC attempt times before distillation, sort fresh groups first then least-recent attempts,
retain every pending group's watermark protection, and preserve the per-cycle attempt cap.
Test rejection, exceptions, restart, mixed groups, retry rotation and persistence failure.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/memory/dream/runner.py` | MODIFY | Scoped recovery/fairness implementation |
| `packages/ai-parrot/tests/memory/dream/test_runner_fairness.py` | CREATE | Behavioral regression tests |

## Codebase Contract

Use the verified imports and signatures in spec §6. All referenced anchors were re-read at task authoring.
Existing symbols: DreamCycleRunner.run_cycle, BrainStore.remember, BrainService._drain_tenant,
SQLiteEpisodeBackend.get_forgotten_derivations. Runner may use the existing _episodic_store._backend
access pattern and backend.update_metadata. Does NOT Exist: a cross-store transaction or generic
public store metadata-patch method. Do not introduce either.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/memory/dream/runner.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/memory/dream/test_runner_fairness.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/memory/dream/runner.py#DreamCycleRunner.run_cycle",
    "sym:packages/ai-parrot/src/parrot/memory/dream/brain.py#BrainStore.remember",
    "sym:packages/ai-parrot/src/parrot/memory/dream/service.py#BrainService._drain_tenant",
    "sym:packages/ai-parrot/src/parrot/memory/episodic/backends/sqlite.py#SQLiteEpisodeBackend.get_forgotten_derivations"
  ]
}
```

## Implementation Blueprint

### Ordered steps

1. Add _attempt_order parsing aware ISO timestamps; missing/invalid values rank before attempts.
2. Stable-sort groups after lessonless filtering, before taking the cap; keep deferred watermark tracking.
3. Write dream_attempted_at before distillation, require full count, and let failures abort cleanly.
4. Verify fairness and retry rotation across fresh runner instances and durable backend reopen.

### `packages/ai-parrot/src/parrot/memory/dream/runner.py` (MODIFY)
```python
# Verified occurrences: 1
    async def run_cycle(self, state: DreamState) -> DreamCycleReport:
```
Apply the ordered step for this file at the verified anchor. Preserve its existing public signature.

### `packages/ai-parrot/tests/memory/dream/test_runner_fairness.py` (CREATE)
```python
"""FEAT-944 regression coverage for dream-retry-fairness."""
from pathlib import Path
from typing import Any
import pytest
from parrot.memory.dream import BrainStore, DreamConfig, DreamCycleRunner, DreamState, DistilledKnowledge
from parrot.memory.episodic.backends.sqlite import SQLiteEpisodeBackend
from parrot.memory.episodic.models import EpisodicMemory, MemoryNamespace, EpisodeCategory, EpisodeOutcome
from parrot.memory.episodic.store import EpisodicMemoryStore
```
Build temporary SQLite fixtures with configure/close and scoped eligible episodes. Implement spec §4 cases
using failure injection and actual persisted rereads; no network or provider calls.

### FILL IN checklist

- [ ] Implement the specified metadata behavior and failure branches.
- [ ] Complete every declared regression scenario; leave no implementation placeholders.

## Acceptance Criteria

- [ ] Module M2 fulfills its scope and spec §5.
- [ ] Targeted regression tests and existing privacy/service tests pass.
- [ ] Ruff and Black pass for changed files; no new dependency or public symbol outside spec §3.

## Validation Commands

- `pytest packages/ai-parrot/tests/memory/dream/test_runner_fairness.py -q`
- `pytest packages/ai-parrot/tests/memory/dream/test_runner_privacy.py packages/ai-parrot/tests/memory/dream/test_service.py -q`

## Test Specification

Use real SQLite state and BrainStore pages, stub only the LLM or the failing storage operation.
Assert persisted metadata, readable/deleted pages, unchanged watermark on abort, and bounded attempts.

## Agent Instructions

Implement only in the feature worktree. Validate, commit scoped implementation, record semantic review,
and use parrot sdd task finalize with exact HEAD and green evidence. Never hand-move this task file.

## Completion Note

- Task: TASK-5939
- Feature: dream-runner-fixes
- Implementation SHA: 525e6e9559872dadf032f68b2ec5f063093261cd
- Closed at (UTC): 2026-12-03T02:31:28+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| deviations | none |
| summary | Durable fresh-first attempt ordering and fair retry rotation; 59 selected tests pass; Ruff and Black pass. |
