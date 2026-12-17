# TASK-6517: Coordinate shared raw encoder loads and lease lifetime

**Feature**: FEAT-1035 — Shared Embedding Model Registry for Skills
**Spec**: `sdd/specs/shared-embedding-model-registry.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: none
**Assigned-to**: unassigned

## Context

§3 M1 and AC1–AC3. Repeated agent setup can load a large encoder per session. A lease keeps a shared raw model usable until its owners and running jobs finish, even if a waiter vanishes or administrative cleanup starts.

## Scope

**Ladder**: R7 · reuses EmbeddingRegistry.instance verified: packages/ai-parrot/src/parrot/embeddings/registry.py:104 and eviction verified: packages/ai-parrot/src/parrot/embeddings/registry.py:184. Does NOT Exist `acquire_skill_encoder` (query `rg -n acquire_skill_encoder packages/*/src -g "*.py"`) · est. 125 LOC (M1)

- Add `SkillEncoderLease` and `EmbeddingRegistry.acquire_skill_encoder` with the exact §3 signatures. Keep separate state for raw encoders.
- Coalesce cold loads across event loops within the worker and test failure, capacity, retirement, cancellation and fork isolation.

**NOT in scope**: Provider wrapper changes, skill-store wiring, inference gate cleanup, new settings or dependencies.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/embeddings/registry.py` | MODIFY | Raw lease and registry lifecycle |
| `packages/ai-parrot/tests/embeddings/test_registry.py` | MODIFY | Offline concurrency and lifecycle regression tests |

## Codebase Contract (Anti-Hallucination)

Checked against `3054caf054`. The existing `CacheKey` at `packages/ai-parrot/src/parrot/embeddings/registry.py:40` identifies wrappers. Its LRU can free an active model. The registry reads `EMBEDDING_REGISTRY_MAX_MODELS` via `_max_models` at lines 81–84. The setting is defined in `packages/ai-parrot/src/parrot/conf.py:401`.

### Verified Imports

```python
from parrot.embeddings.registry import EmbeddingRegistry  # verified: packages/ai-parrot/src/parrot/embeddings/registry.py:55
import asyncio
import threading
from concurrent.futures import Future
from typing import Any, Callable, ContextManager
import pytest
```

### Existing Signatures to Use

```python
class EmbeddingRegistry:  # verified: packages/ai-parrot/src/parrot/embeddings/registry.py:55
    def __init__(self, max_models: int = None) -> None:  # verified: packages/ai-parrot/src/parrot/embeddings/registry.py:78
    def instance(cls, max_models: int = None) -> "EmbeddingRegistry":  # verified: packages/ai-parrot/src/parrot/embeddings/registry.py:104
    def _evict_if_needed(self) -> None:  # verified: packages/ai-parrot/src/parrot/embeddings/registry.py:184
    async def get_or_create(self, model_name: str, model_type: str = "huggingface", **kwargs) -> Any:  # verified: packages/ai-parrot/src/parrot/embeddings/registry.py:223
    async def unload(self, model_name: str, model_type: str = "huggingface") -> bool:  # verified: packages/ai-parrot/src/parrot/embeddings/registry.py:310
    def clear(self) -> None:  # verified: packages/ai-parrot/src/parrot/embeddings/registry.py:447
def clean_registry():  # verified: packages/ai-parrot/tests/embeddings/test_registry.py:12
class TestGetOrCreate:  # verified: packages/ai-parrot/tests/embeddings/test_registry.py:66
```

### Does NOT Exist

- `SkillEncoderLease` and `EmbeddingRegistry.acquire_skill_encoder` are introduced here. The wrapper cache offers no raw lease.
- No existing cross-loop owner or inference refcount is provided by the per-key asyncio locks.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/embeddings/registry.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/embeddings/test_registry.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/embeddings/registry.py#EmbeddingRegistry",
    "sym:packages/ai-parrot/src/parrot/embeddings/registry.py#EmbeddingRegistry.__init__",
    "sym:packages/ai-parrot/src/parrot/embeddings/registry.py#EmbeddingRegistry.instance",
    "sym:packages/ai-parrot/src/parrot/embeddings/registry.py#EmbeddingRegistry._evict_if_needed",
    "sym:packages/ai-parrot/src/parrot/embeddings/registry.py#EmbeddingRegistry.get_or_create",
    "sym:packages/ai-parrot/src/parrot/embeddings/registry.py#EmbeddingRegistry.unload",
    "sym:packages/ai-parrot/src/parrot/embeddings/registry.py#EmbeddingRegistry.clear",
    "sym:packages/ai-parrot/tests/embeddings/test_registry.py#clean_registry",
    "sym:packages/ai-parrot/tests/embeddings/test_registry.py#TestGetOrCreate"
  ]
}
```

## Implementation Notes

### Pattern to Follow

Use a short process-local critical section for lookup, pending reservations, ownership and retirement. Share a thread-safe completion across loop-local waiters. Keep a worker-owned completion path even if the initiating loop stops waiting. A lightweight synchronous context pins queued work until the actual worker exits.

### Key Constraints

- Only accept the stable trusted factory from Python settings. Keep its identity separate from user input. Validate nonempty names and reject incompatible loader collisions. Include the canonical identifier and stable defaults for revision, backend, device, precision, file and truncation in raw identity. Private callers handle non-default settings.
- Never hold the registry lock across construction, disposal, blocking waits or awaits. Use an independent raw count capped by `_max_models`. Count loading and retiring keys until drained. An existing compatible key remains available at capacity unless retiring.
- Keep the wrapper `clear` behavior and additionally retire active raw entries. Permit use by existing owners. Reject new owners for a retiring key. Reset inherited locks and entries in a child before using them. Never log text, credentials or sensitive model settings.

### References in Codebase

Use `packages/ai-parrot/src/parrot/embeddings/registry.py:447` for administrative retirement and `packages/ai-parrot/tests/embeddings/test_registry.py:12` for singleton isolation.

## Implementation Blueprint

### Steps (in order)

1. Define the lease and private per-key bookkeeping alongside the registry so the wrapper key, stats and eviction remain stable.
2. Reserve a load before leaving the lock. Construct off-loop and deliver to each loop independently because cancelling one waiter must not abort anyone else.
3. Make acquisition, pinning and teardown race-safe. Drain a completed load with no waiters so cancellation cannot strand capacity.
4. Exercise every transition with local fake encoders and bounded barriers so the test cannot depend on model downloads or arbitrary sleeps.

### `packages/ai-parrot/src/parrot/embeddings/registry.py` (MODIFY)

```python
# occurrences: 1 (verified: grep -Fc 'class EmbeddingRegistry:' packages/ai-parrot/src/parrot/embeddings/registry.py)
# BEFORE and INSIDE — add the lease before and acquisition inside `class EmbeddingRegistry:` (verified: packages/ai-parrot/src/parrot/embeddings/registry.py:55)
# Add the typing names to the existing imports. Keep the existing provider API.
from concurrent.futures import Future
from typing import Any, Callable, ContextManager

class SkillEncoderLease:
    """Hold a borrowed encoder. # shortcut: local encoders only, revisit for a second compatible provider."""
    model: Any
    reused: bool

    def use(self) -> ContextManager[Any]:
        """Reserve a use before scheduling and keep it through worker exit. Reject work after release."""
        # FILL IN: claim the pin atomically and release it exactly once on exit or submission failure (AC2).

    async def release(self) -> None:
        """Relinquish one owner once, allowing queued and running work to drain."""
        # FILL IN: drop ownership once and retire the last unpinned reference (AC3).

# Inside EmbeddingRegistry, alongside get_or_create.
async def acquire_skill_encoder(self, model_name: str, *, loader: Callable[[str], Any]) -> SkillEncoderLease:
    """Join or own one off-loop load. Raise ValueError for invalid names and signal busy capacity."""
    # FILL IN: use a thread-safe Future per load and a shielded loop-local wait (AC1–AC2).
    # FILL IN: reject exhausted or retiring keys with RuntimeError("skill_encoder_busy") (AC3).
    # FILL IN: on cancellation, detach only this waiter. Forget failed results and exceptions (AC2).

# Extend __init__ and clear without changing their signatures.
# FILL IN: guard the separate raw state and reset after fork. Fence late completions by entry identity (AC3).
```

**Why**: An active inference can outlive its coroutine. Counting actual worker uses and pending claims prevents early disposal, while separating the two caches keeps the wrapper eviction contract intact.

### `packages/ai-parrot/tests/embeddings/test_registry.py` (MODIFY)

```python
# occurrences: 1 (verified: grep -Fc 'class TestGetOrCreate:' packages/ai-parrot/tests/embeddings/test_registry.py)
# AFTER — append module-level tests after the complete class `class TestGetOrCreate:` (verified: packages/ai-parrot/tests/embeddings/test_registry.py:66)
# Reuse the autouse clean_registry fixture and existing pytest and asyncio imports.
@pytest.mark.asyncio
async def test_one_cold_load() -> None:
    """Race 32 acquisitions across two keys, including one cancelled waiter."""
    # FILL IN: count constructions and lease reuse, exercise two loops and a responsive heartbeat (AC1–AC2).

@pytest.mark.asyncio
async def test_retry_and_retire() -> None:
    """Exercise failed and abandoned cold loads, capacity, clear, fork reset and double release."""
    # FILL IN: check exceptions, retry and unreferenced state after the last use (AC2–AC3).

@pytest.mark.asyncio
async def test_inference_survives_cleanup() -> None:
    """Cancel the awaiter while the worker remains blocked and retire every owner."""
    # FILL IN: assert the slot stays occupied through worker exit, then becomes available (AC3).
```

**Why**: The tests must demonstrate that sharing is independent of task cancellation and that unrelated keys still make progress.

### FILL IN checklist

- [ ] Verify initial versus reused acquisition, invalid inputs, loader conflicts and the off-loop constructor.
- [ ] Cover queued use, failed submission, worker completion, retiring keys, orphan loads and child-process state.

## Acceptance Criteria

- [ ] AC1–2. One constructor per compatible cold key, independent progress for different keys, observable `reused` and working retry after failure.
- [ ] AC2–3. One cancelled waiter leaves other waiters intact. A released lease refuses new use, and releases are idempotent. Running work survives clear until the final use exits.
- [ ] AC3. No retained model, waiter or failed traceback after draining. Capacity and retiring keys signal exactly `RuntimeError("skill_encoder_busy")`.
- [ ] AC6. Existing and new offline registry tests and lint pass.

## Validation Commands

- `pytest packages/ai-parrot/tests/embeddings/test_registry.py -q`

## Test Specification

- Use a blocking counting loader. The cold initiator sees `reused=False` and joiners see `True`. Compare object identities per key. Release every barrier in cleanup.
- Check clear during construction and inference, all waiters cancelling, failure fan-out, retry, independent wrapper capacity and a fresh child process state. Use bounded timeouts.

## Agent Instructions

1. Work in the feature worktree provisioned by `$sdd-start TASK-6517`. Read the approved spec and verify dependencies in `sdd/tasks/index/shared-embedding-model-registry.json`.
2. Recheck the contracts, anchors and imports against the implementation base before editing. Account for changes introduced by prerequisites.
3. Follow the task lifecycle for assignment and status. Complete all blueprint gaps within the declared files and run the validation commands. Run the repository linter on both changed files.
4. Commit only the declared implementation files. Use `parrot sdd task finalize` with real completion evidence and the exact implementation HEAD for closeout.

## Completion Note


- Task: TASK-6517
- Feature: shared-embedding-model-registry
- Implementation SHA: 4561998ea2008a7cfa7afef28aad6148d7aef775
- Closed at (UTC): 2026-12-16T02:41:43+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: kimi-k3 · Backend: nova · Model: us.moonshotai.kimi-k3 · Attempts: 1 · Duration: 389s · Tokens: 1480250 in / 12503 out |
