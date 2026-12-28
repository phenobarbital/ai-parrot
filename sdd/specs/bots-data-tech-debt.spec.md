---
type: feature
status: approved
base_branch: dev
projects: [ai-parrot, ai-parrot-server]
docs:
  policy: none
---

# Feature Specification — Dataset refresh isolation and turn measurements

**Feature ID**: FEAT-1057
**Status**: approved
**Date**: 2026-12-19
**Author**: agent:sdd-fix:a46b5f4a

## 1. Problem

Private refresh calls couple the agent to service internals. Shared snapshots can block initial access or
expose a mutable frame when copy-on-write is unavailable. Current timing conflates catalog lookup with
waiting for another session, and borrowed stream recorders miss the first content chunk.

## 2. Scope and worktree

One worktree from origin/dev. Retain the current authorization and version checks, lazy fallback,
process-local polling and sanitized metrics. A timeout must not cancel unrelated sessions.
The 30-second load limit is a proposed configurable default, independent of session deadlines.

## 3. Module breakdown and interface skeletons

### Expose refresh status and document adoption limits

issue:b1e8a602ca7b, issue:8580a5b2654c

- `packages/ai-parrot/src/parrot/tools/dataset_manager/refresh.py` (DatasetRefreshService._local_control, DatasetRefreshService._overlay, DatasetRefreshService._binding_status). Add public local_snapshot_status(binding, snapshot) -> DatasetRefreshStatus and async binding_status(binding) -> DatasetRefreshStatus. Keep local age/version overlay in the service and delegate remote reads to _binding_status.
- `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py` (DatasetEntry._refresh_local_status, DatasetManager._refresh_status, DatasetManager._bound_entries). Use service status methods with the existing error fallbacks. Expose a read-only bound-entry iterator for the agent, preserving internal callers and avoiding toolkit registration.
- `packages/ai-parrot/src/parrot/bots/data.py` (PandasAgent._plan_refresh_frames, PandasAgent._start_refresh_operation). Use the public iterator in both sites. Add # shortcut: explaining that overlapping standalone operations retain active versions until idle.
- `packages/ai-parrot-server/src/parrot/scheduler/dataset_refresh.py` (DatasetRefreshScheduler.refresh_due). Add # shortcut: beside the schedule explaining five-second process-local polling plus queue delay. Preserve cadence.
- `packages/ai-parrot/tests/tools/dataset_manager/test_dataset_refresh_snapshots.py` (_Harness.__init__, TestRefreshSnapshotScopes.test_nested_scope_reuses_pin_and_unscoped_reads_adopt). Extend the harness to assert public status access, pinned local versions, remote errors and overlap without exposing private state to callers.

### Bound catalog loading and isolate adopted frames

issue:cd697c4c8cb5

- `packages/ai-parrot/src/parrot/bots/data.py` (PandasAgent._owner_load, PandasAgent._publish_catalog_snapshots, PandasAgent._adopt_catalog_snapshots, PandasAgent.ask_stream). Bound the shared cold load inside the owner task with asyncio.wait_for and a positive policy timeout. Keep shielded waiters, propagate cancellation, leave failed loads retryable and unprimed. Guard a missing owner. Document the sessionless streaming fallback.
- `packages/ai-parrot/src/parrot/tools/dataset_manager/catalog_snapshots.py` (DatasetCachePolicy, _SnapshotVersion, CatalogSnapshotCache._eligible_descriptors, CatalogSnapshotCache._load_key, _canonical_fingerprint). Add load_timeout_seconds with positive validation and a 30s default. Factor a shared fingerprint builder using the exact current canonical fields. Compute immutable frame safety once before publishing each version.
- `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py` (DatasetManager._snapshot_frame_is_safe, DatasetManager._snapshot_frame_for_adoption, DatasetManager._snapshot_binding_fingerprint, DatasetManager.seed_public_snapshot). Reuse the shared builder after authorization. Skip unsafe versions, prune stale seed names, preserve replacements. Permit shallow copies only with verified pandas CoW, otherwise deep-copy. Avoid scanning every object column per adoption.
- `packages/ai-parrot/tests/datacatalog/test_dataset_manager_catalog.py` (test_copy_isolation, test_session_provenance). Extend isolation cases with disabled CoW, unsafe object cells, stale seeds, exact and mismatched fingerprints and a safety scan counter.
- `packages/ai-parrot-server/tests/handlers/test_dataset_refresh_sessions.py` (TestCatalogSessionSnapshotAdoption.test_catalog_session_slugs_adopt_public_snapshots). Simulate blocked and failed owner loads with events. Verify lazy fallback, retry, missing owner and sessionless behavior.

### Type turn summaries and time the first AgentTalk chunk

issue:70cc7a962340

- `packages/ai-parrot/src/parrot/core/events/lifecycle/events/invoke.py` (TurnPerformanceEvent). Type performance with the frozen TurnPerformanceMetrics model. Retain optionality, mapping input and JSON round trips. Avoid circular imports.
- `packages/ai-parrot/src/parrot/observability/turn.py` (TurnPerformanceRecorder.add, current_turn_recorder, capture_turn_performance). Expose a context manager for binding an existing recorder and restoring its token in finally. Add a first-chunk method using the recorder start clock and existing first-sample behavior.
- `packages/ai-parrot/src/parrot/bots/abstract.py` (measured_turn, AbstractBot._emit_turn_performance). Use the public context manager around each anext and close, never across yield. Emit the typed summary once and retain hook and wire compatibility.
- `packages/ai-parrot-server/src/parrot/handlers/agent.py` (AgentTalk._handle_stream_response). Mark the first delivered content chunk on the active recorder once for plain and SSE streams. Exclude metadata, errors and empty streams.
- `packages/ai-parrot/tests/unit/observability/test_metrics_subscriber.py` (test_turn_performance_metrics). Check model and mapping input, JSON compatibility, token restoration, cancellation and nested recorder reuse.
- `packages/ai-parrot-server/tests/manager/test_scoped_bot_lifecycle.py` (TestAgentTalkTurnSummary, TestTurnScopeDirect.test_turn_performance_event_emitted). Use the handler fake to verify one first sample across multiple chunks, absent on empty and non-streaming responses. Update event assertions to use model attributes and serialized keys.
- `packages/ai-parrot/src/parrot/observability/subscribers/metrics.py` (MetricsSubscriber._on_turn_performance). Convert the typed summary with model_dump before reading mapping keys. Keep missing payload safe.

### Measure actual shared owner waits

issue:70cc7a962340

- `packages/ai-parrot/src/parrot/bots/data.py` (PandasAgent._publish_catalog_snapshots). Measure snapshot_wait_ms only around joining an existing live owner task with the active recorder and monotonic elapsed milliseconds. Preserve timeout and cancellation behavior.
- `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py` (DatasetManager._record_catalog_adoption, DatasetManager.seed_public_snapshot). Remove catalog-row read duration from snapshot_wait_ms and retire the obsolete wait_ms argument. Keep hit and miss counts.
- `packages/ai-parrot-server/tests/handlers/test_dataset_refresh_sessions.py` (TestTurnDataPhases.test_two_sessions_cold_then_warm). Drive two sessions against one blocked load. Only the joiner records wait time. A warm row read contributes no shared wait.

## 4. Test specification

Use in-memory fakes and controlled asynchronous barriers. No external data or timing-sensitive sleeps.
Run the relevant existing tests per module and the full contract before handoff.

### Validation Contract

tests:
- packages/ai-parrot/tests/tools/dataset_manager/test_dataset_refresh_snapshots.py
- packages/ai-parrot/tests/datacatalog/test_dataset_manager_catalog.py
- packages/ai-parrot-server/tests/handlers/test_dataset_refresh_sessions.py
- packages/ai-parrot/tests/unit/observability/test_metrics_subscriber.py
- packages/ai-parrot-server/tests/manager/test_scoped_bot_lifecycle.py
markers: none

## 5. Acceptance criteria

- [ ] Pinned status keeps local age and version while remote failures preserve the fallback.
- [ ] No cross-module private refresh calls remain in these sites. Both FEAT-1027 shortcuts are identified.
- [ ] Timeout leaves a retryable lazy manager. Cancelling one waiter does not cancel shared work.
- [ ] Sibling mutations stay isolated with CoW off. Unauthorized or unsafe frames never adopt.
- [ ] One safety scan per publication and identical canonical fingerprints for matching trusted bindings.
- [ ] Typed event serialization retains the existing JSON contract and sanitized fields.
- [ ] Streaming first-chunk timing is set once without a second summary or leaked recorder.
- [ ] Only a real shared-load join contributes snapshot wait time.
- [ ] Hit and miss accounting survives removal of the row read timer.

## 6. Codebase contract

Use DatasetRefreshService and DatasetManager in tools/dataset_manager, PandasAgent in bots/data.py,
TurnPerformanceMetrics and TurnPerformanceRecorder in observability/turn.py and AgentTalk in server handlers.
Retain existing event keys, identity exclusions and wire format. Do not expose refresh internals as LLM tools.
Keep the subscription and test consumers synchronized with the typed event. No provider SDK calls.

## 7. External dependencies

No new packages. Use existing asyncio, pandas, contextlib and Pydantic facilities.
