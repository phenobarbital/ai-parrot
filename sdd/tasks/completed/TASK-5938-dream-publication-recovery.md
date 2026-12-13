# TASK-5938: Recover interrupted dream page publication

**Feature**: FEAT-944 — Dream runner fixes
**Spec**: `sdd/specs/dream-runner-fixes.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M
**Depends-on**: none
**Assigned-to**: agent:sdd-fix:794d88fb
**Discovered-from**: `issue:a2c948c8af9a`

## Context

Resolve the claimed ledger issue using spec module M1. The full spec defines the
metadata contract, failure behavior, test cases and concurrency boundary.

## Scope

Persist all intended page IDs before publication with complete write-count checks; share deterministic ID
calculation; include pending IDs in direct forgetting and SQLite drain selection; only acknowledge an
episode once all its pages are removed. Preserve retries and old pending IDs. Add SQLite restart and
partial-failure regression tests. No changes to unrelated memory policies.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/memory/dream/runner.py` | MODIFY | Scoped recovery/fairness implementation |
| `packages/ai-parrot/src/parrot/memory/dream/brain.py` | MODIFY | Scoped recovery/fairness implementation |
| `packages/ai-parrot/src/parrot/memory/dream/service.py` | MODIFY | Scoped recovery/fairness implementation |
| `packages/ai-parrot/src/parrot/memory/episodic/backends/sqlite.py` | MODIFY | Scoped recovery/fairness implementation |
| `packages/ai-parrot/tests/memory/dream/test_runner_recovery.py` | CREATE | Behavioral regression tests |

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
      "path": "packages/ai-parrot/src/parrot/memory/dream/brain.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/memory/dream/service.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/memory/episodic/backends/sqlite.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/memory/dream/test_runner_recovery.py",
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

1. Extract the existing ID formula into BrainStore.page_id_for; call it from remember and the runner.
2. Before remember, merge page ID into each episode's consolidation_pending list; require one updated row.
3. Keep all pending IDs after publication; require full mark_consolidated count before success counters.
4. Extend SQLite query to include pending lists and service deletion to handle all IDs before acknowledgement.
5. Inject failures and restart SQLite in the new regression tests to verify durable behavior.

### `packages/ai-parrot/src/parrot/memory/dream/runner.py` (MODIFY)
```python
# Verified occurrences: 1
    async def run_cycle(self, state: DreamState) -> DreamCycleReport:
```
Apply the ordered step for this file at the verified anchor. Preserve its existing public signature.

### `packages/ai-parrot/src/parrot/memory/dream/brain.py` (MODIFY)
```python
# Verified occurrences: 1
    async def remember(
```
Apply the ordered step for this file at the verified anchor. Preserve its existing public signature.

### `packages/ai-parrot/src/parrot/memory/dream/service.py` (MODIFY)
```python
# Verified occurrences: 1
    async def _drain_tenant(self, tenant_id: str, limit: int) -> list[str]:
```
Apply the ordered step for this file at the verified anchor. Preserve its existing public signature.

### `packages/ai-parrot/src/parrot/memory/episodic/backends/sqlite.py` (MODIFY)
```python
# Verified occurrences: 1
    async def get_forgotten_derivations(
```
Apply the ordered step for this file at the verified anchor. Preserve its existing public signature.

### `packages/ai-parrot/tests/memory/dream/test_runner_recovery.py` (CREATE)
```python
"""FEAT-944 regression coverage for dream-publication-recovery."""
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

- [ ] Module M1 fulfills its scope and spec §5.
- [ ] Targeted regression tests and existing privacy/service tests pass.
- [ ] Ruff and Black pass for changed files; no new dependency or public symbol outside spec §3.

## Validation Commands

- `pytest packages/ai-parrot/tests/memory/dream/test_runner_recovery.py -q`
- `pytest packages/ai-parrot/tests/memory/dream/test_runner_privacy.py packages/ai-parrot/tests/memory/dream/test_service.py -q`

## Test Specification

Use real SQLite state and BrainStore pages, stub only the LLM or the failing storage operation.
Assert persisted metadata, readable/deleted pages, unchanged watermark on abort, and bounded attempts.

## Agent Instructions

Implement only in the feature worktree. Validate, commit scoped implementation, record semantic review,
and use parrot sdd task finalize with exact HEAD and green evidence. Never hand-move this task file.

## Completion Note

- Task: TASK-5938
- Feature: dream-runner-fixes
- Implementation SHA: 3f4aa915f8c30e0dba0d63a49c83a3c171e20f39
- Closed at (UTC): 2026-12-03T02:28:41+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| deviations | Two existing zip calls now explicitly retain strict=False behavior; formatter applied to scoped files. |
| summary | Durable publication intents and all-page forget recovery; 50 tests pass; Ruff and Black pass. |
