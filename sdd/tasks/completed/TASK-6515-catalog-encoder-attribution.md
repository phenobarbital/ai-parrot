# TASK-6515: Catalog and encoder attribution

**Feature**: FEAT-1037 — Agent Turn Performance Metrics
**Spec**: `sdd/specs/agent-turn-performance-metrics.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6509 — **and, outside this feature, FEAT-1034 and FEAT-1035 merged into `dev` (blocking)**
**Assigned-to**: unassigned

---

## Context

Spec §2 ("Separate caller-view resolution from snapshot lookup, fetch, waiting, preload and
embedding acquisition … Count an adoption attempt only for an eligible entry … Do not infer a warm
encoder from a short elapsed time") and §3 Module 4. Resolved open question: **M4 is blocked until
FEAT-1034 (shared catalog dataset snapshots) and FEAT-1035 (shared embedding model registry) are
merged into `dev`**, so actual adoption and lease outcomes exist; no null-only placeholder ships.

---

## Scope

**Ladder**: R7 · reuses caller resolution (`handlers/user_objects.py:698`) and model initialization (`skills/store.py:275`) · est. 55 LOC

- **Step 0 — gate (mandatory)**: before any edit, verify on the worktree base that BOTH features
  landed:
  - FEAT-1034: `rg -n "seed_public_snapshot|CatalogSnapshotCache|borrow_catalog_snapshots" packages/*/src -g "*.py"` returns matches;
  - FEAT-1035: `rg -n "acquire_skill_encoder|SkillEncoderLease" packages/*/src -g "*.py"` returns matches.

  If either is empty: STOP. Leave the task `pending` (not `done-with-issues`), report
  "blocked: FEAT-1034/FEAT-1035 not merged" and implement nothing.
- Time caller-view resolution (`catalog.resolve(caller)` in `_configure_catalog_dataset_manager`)
  into `catalog_resolution_ms`. No user identifiers enter metrics.
- Add `DatasetManager._record_catalog_adoption(*, hits, misses, wait_ms)`: counts ONLY eligible
  entries (an already-current seed counts as an adoption attempt; a bypass carries no hit or miss);
  `wait_ms` → `snapshot_wait_ms`; replay of an actual fetch → `dataset_fetch_ms`.
- Add `SkillRegistry._record_encoder_acquisition(*, reused, elapsed_ms)`: `embedding_acquisition_ms`
  and `record_encoder(reused)`; `reused=None` when unknown/inapplicable (private encoder, injected
  object, sharing disabled). Read `reused` from the FEAT-1035 lease, never infer it from timing.
- Cold startup outside a request is excluded (no active recorder → no-op).
- Add `test_data_phase_counts` and `test_two_sessions_cold_then_warm` tests.

**NOT in scope**: changing FEAT-1034/1035 behavior or their opt-outs; exposing names, filters,
policy outcomes or model keys.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/src/parrot/handlers/user_objects.py` | MODIFY | Time caller-view resolution |
| `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py` | MODIFY | `_record_catalog_adoption`, fetch timing |
| `packages/ai-parrot/src/parrot/skills/store.py` | MODIFY | `_record_encoder_acquisition` at lease acquisition |
| `packages/ai-parrot-server/tests/handlers/test_dataset_refresh_sessions.py` | MODIFY | Phase-count tests |

---

## Codebase Contract (Anti-Hallucination)

> Anchors verified against `885535afa8` (before FEAT-1034/1035). Both features edit these files:
> **re-grep every anchor after the gate passes** and use the post-merge lines.

### Verified Imports
```python
from parrot.tools.dataset_manager.tool import DatasetManager  # verified: packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:794
from parrot.skills.store import SkillRegistry  # verified: packages/ai-parrot/src/parrot/skills/store.py:198
from parrot.observability.turn import current_turn_recorder, capture_turn_performance  # created by TASK-6509
```

### Existing Signatures to Use
```python
# packages/ai-parrot-server/src/parrot/handlers/user_objects.py
class UserObjectsHandler:  # line 45
    async def _configure_catalog_dataset_manager(self, request_session, agent, agent_name, context, catalog: DataCatalog, *, request=None, scope=None, permission_context=None) -> DatasetManager:  # line 698 (occurrences: 1)
        view = await catalog.resolve(caller)   # line 732 — the caller-view resolution to time
        descriptors = view.datasources()

# packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py
class DatasetManager(AbstractToolkit):  # line 794
    async def replay_datasources(self, datasources: Sequence[Any]) -> list[str]:  # line 2909 (occurrences: 1)

# packages/ai-parrot/src/parrot/skills/store.py
class SkillRegistry:  # line 198
    async def configure(self, extraction_llm: Any | None = None, embedding_model: Any | None = None) -> None:  # line 275 (occurrences: 1) — FEAT-1035 adds `*, share_embedding_model`

# After FEAT-1035 (spec shared-embedding-model-registry §3): EmbeddingRegistry.acquire_skill_encoder(...) -> SkillEncoderLease with `.reused: bool`
# After FEAT-1034 (spec shared-catalog-dataset-snapshots): seed_public_snapshot / borrow_catalog_snapshots adoption outcomes

# packages/ai-parrot-server/tests/handlers/test_dataset_refresh_sessions.py
class TestRefreshSessionCatalogs:  # line 123 (occurrences: 1)
```

### Does NOT Exist
- ~~`_record_catalog_adoption`~~, ~~`_record_encoder_acquisition`~~ — not defined (verified `rg`).
- ~~a timing-based warm/cold heuristic~~ — forbidden by spec §2.
- ~~`acquire_skill_encoder` / `seed_public_snapshot` at HEAD 885535afa8~~ — they arrive with FEAT-1035 / FEAT-1034 (hence the gate).

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot-server/src/parrot/handlers/user_objects.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/skills/store.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-server/tests/handlers/test_dataset_refresh_sessions.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-server/src/parrot/handlers/user_objects.py#UserObjectsHandler._configure_catalog_dataset_manager",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager.replay_datasources",
    "sym:packages/ai-parrot/src/parrot/skills/store.py#SkillRegistry",
    "sym:packages/ai-parrot/src/parrot/skills/store.py#SkillRegistry.configure"
  ]
}
```

---

## Implementation Blueprint

### Steps (in order)
1. Run the Step 0 gate — *why*: resolved open question; without the owners' outcomes the counters would be guesses.
2. Re-grep all anchors on the merged base — *why*: FEAT-1034/1035 edit the same files.
3. Add the two `_record_*` methods and call them where the owners report outcomes — *why*: "Read adoption and acquisition outcomes directly from their owners".
4. Time `catalog.resolve` — *why*: the 4.6 s view resolution must be separable from model time.
5. Tests.

### `packages/ai-parrot-server/src/parrot/handlers/user_objects.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF '    async def _configure_catalog_dataset_manager(' user_objects.py) — re-verify post-merge
# REPLACE `        view = await catalog.resolve(caller)` with:
        _resolve_started = time.perf_counter()
        try:
            view = await catalog.resolve(caller)
        finally:
            from parrot.observability.turn import current_turn_recorder

            _recorder = current_turn_recorder()
            if _recorder is not None:
                _recorder.add("catalog_resolution_ms", (time.perf_counter() - _resolve_started) * 1000)
# user_objects.py does NOT import `time` (verified: grep -cE '^import time' → 0) — add `import time`; no-op when disabled (AC1)
```

### `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py` (MODIFY)
```python
# Insert ABOVE `    async def replay_datasources(self, datasources: Sequence[Any]) -> list[str]:` (occurrences: 1, re-verify post-merge)
    def _record_catalog_adoption(self, *, hits: int, misses: int, wait_ms: float) -> None:
        """Count eligible entries only. Never record names, filters or policy outcomes."""
        from parrot.observability.turn import current_turn_recorder

        recorder = current_turn_recorder()
        if recorder is None:
            return
        recorder.add("dataset_cache_hits", hits)
        recorder.add("dataset_cache_misses", misses)
        recorder.add("snapshot_wait_ms", wait_ms)
# FILL IN: call it from the FEAT-1034 adoption path with eligible-entry counts (bypass -> no call);
# time actual fetch/replay work into dataset_fetch_ms — bounded by spec §2 and AC5
```

### `packages/ai-parrot/src/parrot/skills/store.py` (MODIFY)
```python
# Add on SkillRegistry (near configure, re-verify anchor '    async def configure(' post-merge):
    def _record_encoder_acquisition(self, *, reused: bool | None, elapsed_ms: float) -> None:
        """Report a known lease outcome or unknown. Never emit model keys or user text."""
        from parrot.observability.turn import current_turn_recorder

        recorder = current_turn_recorder()
        if recorder is None:
            return
        recorder.add("embedding_acquisition_ms", elapsed_ms)
        recorder.record_encoder(reused)
# FILL IN: call it in configure() around the FEAT-1035 lease acquisition with reused=lease.reused;
# reused=None on the private / injected / disabled paths — bounded by spec §2 "Unknown reuse stays null"
```

### `packages/ai-parrot-server/tests/handlers/test_dataset_refresh_sessions.py` (MODIFY)
```python
# APPEND at end of file (anchor 'class TestRefreshSessionCatalogs:' occurrences: 1)
class TestTurnDataPhases:
    """FEAT-1037 test_data_phase_counts and test_two_sessions_cold_then_warm."""

    @pytest.mark.asyncio
    async def test_cold_hit_wait_bypass(self):
        # FILL IN: cold -> misses; hit -> hits; wait -> snapshot_wait_ms; bypass -> no hit/miss
        ...

    @pytest.mark.asyncio
    async def test_encoder_unknown_fresh_reused(self):
        # FILL IN: None / False / True mapped to embedding_model_reused
        ...

    @pytest.mark.asyncio
    async def test_two_sessions_cold_then_warm(self):
        # FILL IN: two fetches outside the turn; each session -> 2 hits, 0 misses, no fetch; identical with collection off
        ...

    def test_no_caller_information_serialized(self):
        # FILL IN: sentinel user/tenant/dataset names absent from summary.model_dump_json()
        ...
```

### FILL IN checklist
- [ ] Step 0 gate executed and reported
- [ ] adoption call site + fetch timing — spec §2 / AC5
- [ ] encoder acquisition call site — spec §2
- [ ] test bodies

---

## Acceptance Criteria

- [ ] Gate verified: FEAT-1034 and FEAT-1035 symbols present on the base
- [ ] Cache, setup, catalog and encoder fields reproduce the synthetic cold and warm traces (AC5)
- [ ] No caller information in serialized output (AC2)
- [ ] Unknown reuse stays null (spec §2)

---

## Validation Commands

- `pytest packages/ai-parrot-server/tests/handlers/test_dataset_refresh_sessions.py -q`

---

## Test Specification

See `TestTurnDataPhases` above.

---

## Agent Instructions

1. Work in the feature worktree; confirm TASK-6509 is `done` and run the Step 0 gate FIRST.
2. If the gate fails, stop — do not mark in-progress, do not edit.
3. Otherwise re-verify anchors, mark in-progress, implement; validate with
   `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-server/src`.
4. Commit only the listed files; `parrot sdd task close TASK-6515 agent-turn-performance-metrics verified`.

---

## Completion Note


- Task: TASK-6515
- Feature: agent-turn-performance-metrics
- Implementation SHA: a17c6bbbf7a47c24db1dbc6fcb4099ba4ca305bc
- Closed at (UTC): 2026-12-17T00:01:41+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: 376s · Tokens: n/a |
