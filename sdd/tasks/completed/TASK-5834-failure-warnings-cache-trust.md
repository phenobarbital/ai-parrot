# TASK-5834: Failure warnings trust the cache only for session-bound namespaces

**Feature**: FEAT-930 — Episodic Cache and Redacted-Review Fixes
**Spec**: `sdd/specs/episodic-cache-fixes.spec.md`
**Discovered-from**: `issue:48cced521c2d`
**Status**: done
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: none
**Assigned-to**: unassigned

---

## Context

Spec §2 item 2 / Module 2. `EpisodicMemoryStore.get_failure_warnings` (store.py:1148) reads
`self._cache.get_failures(namespace, ...)` and treats any non-`None` answer as complete. The cache keeps each episode only
under the exact namespace it was recorded with, but the backend filter of a session-unset namespace also matches every
session-scoped episode. A user-level read (the namespace HOTFIX-80222ad2ca22-2 routes `get_context_for_query` warnings
onto) therefore drops the user's session-scoped failures whenever one sessionless failure is cached
(`issue:48cced521c2d`).

---

## Scope

- Consult the cache in `get_failure_warnings` only when `namespace.session_id is not None`; otherwise fall through to the
  existing `_read_matching` / full-scope backend read.
- Add regression tests: user-level read with a cache includes session-scoped failures; session-bound read is still served
  from the cache.

**NOT in scope**: `_get_scoped_recent` (already sound: callers pass `limit=count`); cache write paths; the cache key format
(TASK-5833); `record_tool_episode` / `review` (TASK-5835).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/memory/episodic/store.py` | MODIFY | Session-bound guard on the failure-warnings cache read |
| `packages/ai-parrot/tests/test_episodic_memory.py` | MODIFY | Two `TestStoreIntegration` regression tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
from unittest.mock import AsyncMock, patch  # verified: test_episodic_memory.py:16
from parrot.memory.episodic.models import EpisodeOutcome, MemoryNamespace  # verified: test_episodic_memory.py:23-30
from parrot.memory.episodic.store import EpisodicMemoryStore  # verified: test_episodic_memory.py:35
```

### Existing Signatures to Use

```python
# packages/ai-parrot/src/parrot/memory/episodic/store.py
async def get_failure_warnings(self, namespace: MemoryNamespace, current_query: str | None = None,
                               max_warnings: int = 5) -> str:  # line 1148
#   lines 1186-1190:
#       if self._cache is not None:
#           recent_failures = await self._cache.get_failures(namespace, limit=max_warnings)
#       if recent_failures is None:
#           recent_failures = await self._read_matching(namespace, failures_only=True)
async def record_episode(self, namespace, situation, action_taken, outcome, ..., error_message=None, error_type=None, ...)

# packages/ai-parrot/tests/test_episodic_memory.py
def sample_namespace() -> MemoryNamespace:  # line 250 — MemoryNamespace(tenant_id="test", agent_id="test-agent", user_id="user-1")
def episodic_store_with_cache(faiss_backend, mock_embedding_provider, mock_reflection_engine, redis_cache) -> EpisodicMemoryStore:  # line 301
class TestStoreIntegration:  # line 901
    async def test_store_failure_warnings_format(self, episodic_store, sample_namespace) -> None:  # line 960
```

### Does NOT Exist

- No failures-count API on the backend (`count()` counts every episode in the filter).
- No public "cache is complete" predicate on `EpisodeRedisCache`.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/memory/episodic/store.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/test_episodic_memory.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/memory/episodic/store.py#EpisodicMemoryStore.get_failure_warnings",
    "sym:packages/ai-parrot/src/parrot/memory/episodic/cache.py#EpisodeRedisCache.get_failures"
  ]
}
```

---

## Implementation Notes

- Call `get_failure_warnings` without `current_query` in the tests, so the semantic-recall branch does not mask the cache
  path.
- To prove the session-bound read is cache-served, patch the backend read methods (`get_recent`, `count`, and
  `get_recent_matching` when present) to raise; `get_failure_warnings` swallows read errors and would return `""`.

---

## Implementation Blueprint

### Steps (in order)

1. Guard the cache read with `namespace.session_id is not None` and say why in a comment — *why*: exact-key cache vs.
   prefix-scope backend filter.
2. Add the two tests to `TestStoreIntegration`.

### `packages/ai-parrot/src/parrot/memory/episodic/store.py` (MODIFY)

```python
# occurrences: 1 (verified: grep -c '                recent_failures = await self._cache.get_failures(namespace, limit=max_warnings)' store.py)
# REPLACE store.py:1187-1188
            # The cache holds an episode only under the exact namespace it was recorded with, while a session-unset
            # namespace's backend filter also matches every session-scoped episode: only a session-bound read may
            # take the cached answer as complete (issue:48cced521c2d).
            if self._cache is not None and namespace.session_id is not None:
                recent_failures = await self._cache.get_failures(namespace, limit=max_warnings)
```

**Why this shape**: spec §2 item 2; the fallback chain below it is unchanged.

### `packages/ai-parrot/tests/test_episodic_memory.py` (MODIFY)

```python
# occurrences: 1 (verified: grep -c '    async def test_store_failure_warnings_format(' test_episodic_memory.py)
# AFTER — insert as new TestStoreIntegration methods next to `test_store_failure_warnings_format` (line 960)
    @pytest.mark.asyncio
    async def test_user_level_warnings_include_session_failures_with_cache(
        self,
        episodic_store_with_cache: EpisodicMemoryStore,
        sample_namespace: MemoryNamespace,
    ) -> None:
        """issue:48cced521c2d: a cached sessionless failure does not hide the user's session-scoped failures."""
        # FILL IN: record one FAILURE under sample_namespace + session_id and one under sample_namespace;
        #          assert both situations appear in get_failure_warnings(sample_namespace) — bounded by AC-1

    @pytest.mark.asyncio
    async def test_session_bound_warnings_still_read_the_cache(
        self,
        episodic_store_with_cache: EpisodicMemoryStore,
        sample_namespace: MemoryNamespace,
    ) -> None:
        """A session-bound read is answered from the cache without reading the backend."""
        # FILL IN: record a FAILURE under the session namespace, patch backend reads to raise,
        #          assert its situation appears in get_failure_warnings(session namespace) — bounded by AC-2
```

### FILL IN checklist

- [ ] User-level read includes the session-scoped and the sessionless failure.
- [ ] Session-bound read is served without a backend read.

---

## Acceptance Criteria

- [ ] With a Redis cache, `get_failure_warnings` on a session-unset namespace includes the user's session-scoped failures
      (the first test fails on the pre-fix code).
- [ ] A session-bound namespace is still answered from the cache.
- [ ] `ruff check` and `black --check` are clean on both files.

## Validation Commands

- `pytest packages/ai-parrot/tests/test_episodic_memory.py -q`
- `pytest packages/ai-parrot/tests/memory/unified/test_manager_real_store.py -q`

---

## Test Specification

Spec §4 rows `test_user_level_warnings_include_session_failures_with_cache` and
`test_session_bound_warnings_still_read_the_cache`.

---

## Agent Instructions

1. Work in the feature worktree (`parrot sdd worktree ensure --slug episodic-cache-fixes --feature-id FEAT-930`).
2. Read the spec; verify the Codebase Contract; set `in-progress` in `sdd/tasks/index/episodic-cache-fixes.json`.
3. Implement from the blueprint; run the Validation Commands with `PYTHONPATH=<worktree>/packages/ai-parrot/src`.
4. Commit only the listed files; close with `scripts/sdd/close_task.sh TASK-5834 episodic-cache-fixes verified`; fill the
   Completion Note and commit the SDD state.

---

## Completion Note

**Completed by**: agent:sdd-fix:5d2639dd (/sdd-fix fixgroup:abd2108c03f3)
**Date**: 2026-12-01
**Notes**: Implementation commit `9325ca01c9`. `get_failure_warnings` consults `EpisodeRedisCache.get_failures` only when
`namespace.session_id is not None`; a session-unset namespace falls through to `_read_matching` / the full-scope backend
read. Two `TestStoreIntegration` tests: the user-level read with a cache returns the session-scoped and the sessionless
failure (fails on the pre-fix `store.py`, checked by reverting only that file), and a session-bound read is still served
from the cache with `get_recent`/`count` patched to raise (passes before and after, as a guard). `test_episodic_memory.py`
+ `test_manager_real_store.py` + `test_recall.py`: 95 passed; ruff and black clean. Resolves `issue:48cced521c2d`.

**Deviations from spec**: none
