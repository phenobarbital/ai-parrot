# TASK-5825: The user-memory forget reaches the brain pages derived from the episodes it cites (R7)

**Feature**: FEAT-889 — Agent's Brain
**Spec**: `sdd/specs/agent-brain.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-5809, TASK-5822, TASK-5824
**Assigned-to**: unassigned
**Discovered-from**: `issue:7fcd5d52f2be`

## Context

Second half of `issue:7fcd5d52f2be` (see TASK-5824): spec requirement **R7**, "The user-memory `forget`
operation calls `BrainService.forget_derived()`" — no caller exists.

How the pieces stand today:

- The only user-memory forget is `AgentMemoryToolkit.memory_forget` (also `wikitoolkit memory forget`). It
  calls `UserMemoryStore.forget`, which queues the fact's source episode ids (its `episode:` evidence refs
  and the command's) in `user_derivative_forgets` — and nothing ever reads that queue.
- The toolkit's manager comes from `create_memory_manager`, which never builds a brain; only the agent
  mixin attaches a `BrainService`. Both use the SQLite episode backend, which has a scoped `get_by_ids`.
- `forget_derived(tenant_id, episodes)` needs episode objects (their `consolidated_into` metadata).
- A cited episode not consolidated yet would still be consolidated by a later cycle.

Design decision (this `/sdd-fix` session): do NOT add the turn's response episode to auto-extracted
facts. `UserMemoryStore._has_new_evidence` re-admits a forgotten explicit claim when it carries evidence
the forget did not block, so a per-turn episode ref would let every re-extraction resurrect a forgotten
fact. Forget reaches the pages derived from the episodes a fact or forget command actually cites.

## Scope

- `UnifiedMemoryManager.forget_user_knowledge(command, *, scope, brain_service=None)`: commit the forget;
  on `applied` or `duplicate` (a retry), read the queue entries of that forget, resolve them to episodes
  limited to the requesting user (`tenant_id`, `agent_id`, `user_id`), delete their pages with
  `forget_derived`, mark them `forgotten`, and clear the queue entries. Any brain-side failure is logged
  and leaves the queue for a retry; it never fails or undoes the committed forget.
- `UserMemoryStore.derivative_forgets(tenant_id, forget_event_id)` and
  `complete_derivative_forgets(tenant_id, episode_ids)`.
- `EpisodicMemoryStore.get_episodes(episode_ids, namespace_filter)` (passthrough to `backend.get_by_ids`;
  none, with a WARNING, on a backend without it) and `mark_forgotten(episode_ids)`.
- `is_eligible`: rule 1 also rejects `metadata["forgotten"]`.
- `AgentMemoryToolkit.memory_forget` goes through the manager; with `enable_brain` and no manager brain it
  opens a never-started `BrainService` on the agent's default root (`_brain_for_forget`), dropped on close.
- `wiki/memory/agent-brain.md`: rule 1, how a forget reaches the brain, whole-page deletion across users.

**NOT in scope**: re-distilling the remaining sources (Phase 2, M9), id lookup on non-SQLite backends,
reaching a brain at a custom `brain_root` from the toolkit, a forget tool on the agent itself.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/memory/unified/manager.py` | MODIFY | `forget_user_knowledge`, `_forget_derived_pages` |
| `packages/ai-parrot/src/parrot/memory/user/store.py` | MODIFY | Read and clear the derivative-forget queue |
| `packages/ai-parrot/src/parrot/memory/episodic/store.py` | MODIFY | `get_episodes`, `mark_forgotten` |
| `packages/ai-parrot/src/parrot/memory/dream/eligibility.py` | MODIFY | Forgotten episodes are never eligible |
| `packages/ai-parrot/src/parrot/memory/agent_memory/toolkit.py` | MODIFY | Forget through the manager, with a brain |
| `packages/ai-parrot/tests/memory/dream/test_service.py` | MODIFY | Forget end-to-end through the toolkit |
| `packages/ai-parrot/tests/memory/dream/test_eligibility.py` | MODIFY | Forgotten rule |
| `wiki/memory/agent-brain.md` | MODIFY | Forget path |

## Codebase Contract (Anti-Hallucination)

Verified against `125e953745` on `feat-FEAT-889-agent-brain`, 2026-12-01.

### Verified Imports

```python
from parrot.memory.agent_memory.toolkit import AgentMemoryToolkit
from parrot.memory.dream.service import BrainService
from parrot.memory.user.models import UserKnowledgeCandidate, UserKnowledgeCommand, UserMemoryReceipt
```

### Existing Signatures to Use

- `UserMemoryStore.forget(self, command, *, scope) -> UserMemoryReceipt` — `memory/user/store.py:553`; writes
  `user_derivative_forgets (tenant_id, source_episode_id, forget_event_id, created_at)` (`store.py:81`) from
  `_source_episode_ids` over `episode:` / `episode/v1/` refs (`store.py:33`, `:799`).
- `UserMemoryStore._has_new_evidence(command, blocked_hashes_json)` — `store.py:762`.
- `SQLiteEpisodeBackend.get_by_ids(episode_ids, namespace_filter)` — `memory/episodic/backends/sqlite.py:957`.
- `AbstractEpisodeBackend.update_metadata(episode_ids, patch)` — implemented by all four backends.
- `BrainService.forget_derived(tenant_id, episodes) -> list[str]` — `memory/dream/service.py:129`.
- `AgentMemoryToolkit.memory_forget(self, command)`, `_opened_manager()`, `_request_scope()`, `_close()` —
  `memory/agent_memory/toolkit.py:184`, `:232`, `:239`, `:59`.

### Does NOT Exist

- A reader of `user_derivative_forgets` before this task.
- `get_by_ids` on the FAISS, pgvector or Redis backends.
- A `BrainService` on the manager `create_memory_manager` returns.

## Acceptance Criteria

- [x] **AC-1**: Through the toolkit, forgetting a fact deletes the brain page its cited, consolidated episode
  was distilled into.
- [x] **AC-2**: A cited episode not consolidated yet is marked `forgotten` and a later cycle does not consolidate it.
- [x] **AC-3**: An episode of another user cited by the forget command is neither resolved nor marked.
- [x] **AC-4**: The forget's queue entries are cleared after success; the receipt is the user store's.
- [x] **AC-5**: `is_eligible` rejects an episode with `metadata["forgotten"]`.

## Validation Commands

- `pytest packages/ai-parrot/tests/memory/dream/test_service.py packages/ai-parrot/tests/memory/dream/test_eligibility.py -q`

## Test Specification

`test_forget_removes_derived_brain_pages_through_the_toolkit` (AC-1–AC-4, real mixin brain + toolkit on one
SQLite file, stub distill client); `test_forgotten_episode_rejected` (AC-5). The existing suites under
`packages/ai-parrot/tests/memory/` (`agent_memory`, `user`) run as a regression check outside the
Validation Contract.

## Agent Instructions

Implemented by hand from `/sdd-fix issue:7fcd5d52f2be` (group `fixgroup:1e63b2b4c9ca`) in the feature worktree.
Close with `scripts/sdd/close_task.sh TASK-5825 agent-brain verified`.

## Completion Note

- Task: TASK-5825
- Feature: agent-brain
- Implementation SHA: d15a3e65de
- Closed at (UTC): 2026-12-01T13:13:13+00:00
- Fix commits: ed9c8e4a8d, 63fa2ebbf6
- Resolves: `issue:7fcd5d52f2be` (R7 half, with TASK-5824's R8; claimed by `/sdd-fix`)

Implemented as specified. Decision recorded in Context: no per-turn episode ref on auto-extracted facts,
because `_has_new_evidence` would then re-admit a forgotten explicit claim on every re-extraction. So a forget
reaches the pages of the episodes its fact or the forget command cites explicitly; facts extracted from
conversation turns cite none.

Behaviour to know:
- `forget_derived` deletes whole pages, so a page that also distilled another user's lesson goes with it
  (spec §7, accepted for Phase 1). The test shows two users' lessons in one page.
- Queue entries of episodes outside the requester's scope are cleared without action: they are never honoured.
- On a backend without `get_by_ids` (FAISS, pgvector, Redis) `get_episodes` logs a WARNING and returns none,
  so nothing is deleted; `create_memory_manager` always uses SQLite.
- The toolkit reaches only a brain at the agent's default root; an injected brain with a custom `brain_root`
  is not reachable from it.

Validation:
- `pytest packages/ai-parrot/tests/memory/dream/test_service.py packages/ai-parrot/tests/memory/dream/test_eligibility.py -q`:
  passed (dream suite 53 passed).
- The forget test fails against the pre-change `toolkit.py` (the page survives).
- Regression suites as in TASK-5824: same single pre-existing failure.
- FEAT-889 Validation Contract (13 targets): 124 passed. `ruff` / `black --check -l 120`: clean on the changed files.
- Independent review: codex, two rounds (below).

Review fixes (codex review of 6bdb87be56..d15a3e65de; owner decision 2026-12-01, "the brain deletes the
pages"), ed9c8e4a8d — the forget path was redesigned:
- Findings 1, 3, 6 (CONFIRM): `forget_derived` swallowed per-page failures yet the queue was cleared; a
  running cycle could write a page from an episode forgotten meanwhile; the toolkit's default-root brain
  could miss a custom-root brain and still clear the work. Now `forget_user_knowledge` only marks the
  requester's own cited episodes `forgotten`. `BrainService.drain_forgotten` — run by the scheduler in the
  lease holder, under the cycle lock, after every cycle and on every wake — deletes the pages they were
  consolidated into (including one written after the forget), on the agent's own brain root, and records
  `forgotten_page_removed` only once the page is deleted or absent (`BrainStore.remove_pages`); a failed
  deletion is retried. The toolkit no longer opens a brain. Pages stay readable until the next drain
  (at most `lease_retry_seconds`, 300 s), and only while the agent runs.
- Finding 2 (CONFIRM): the queue is read by tenant and forget event id, which two users can share; only
  the requester's own episodes are marked and their entries cleared, so another user's entries stay.
- Finding 5, lineage (CONFIRM): an `event:<id>` evidence — what extraction gives a fact drawn from a turn —
  now names that turn's response episode (`response_episode_id`), with no new evidence on facts, so the
  forget suppression semantics are unchanged.
- New: `SQLiteEpisodeBackend.get_forgotten_derivations` (json_extract over the payload) with store
  passthroughs `get_forgotten_derivations` / `mark_derivation_removed`; `DreamScheduler(drain=)`.
- Tests: `test_forget_marks_the_users_sources_and_the_brain_drains_their_pages`,
  `test_drain_retries_a_failed_deletion_and_removes_pages_written_after_the_forget`, and
  `test_loop_and_run_now_drain_only_in_the_lease_holder` (`tests/memory/dream/test_scheduler.py`). Mutation
  check: dropping the drain from `run_now`, the `event:` mapping, or the ownership filter each fails one.
- Validation at ed9c8e4a8d: FEAT-889 Validation Contract 126 passed; memory suites 580 passed, 7 skipped,
  1 failed (the pre-existing `test_cross_session_recall` failure, fixed on `dev`).

Review round 2 (codex, on 439502f2fa..ed9c8e4a8d):
- Finding 5 (CONFIRM, fixed in 63fa2ebbf6): `_run_drain` checked the lease before waiting for the cycle lock,
  so a drain queued behind `stop()` could run after the lease was released; it now checks inside the lock.
- Finding 6 (CONFIRM, fixed in 63fa2ebbf6): the drain took the oldest 500 forgotten episodes across all
  tenants, so a tenant whose deletions keep failing could starve the rest; each known tenant scope is now
  drained on its own (`test_drain_does_not_let_a_failing_tenant_starve_another`,
  `test_drain_rechecks_the_lease_inside_the_cycle_lock`; both fail on the previous code).
- Finding 2 (CONFIRM, deferred → `issue:88963719257b`): queue entries carry no principal, so with a shared
  forget event id one user's forget can mark another user's episode; needs a user-memory schema migration.
- Finding 3 (CONFIRM, deferred → `issue:2504ff930098`): a transient failure after the committed forget is only
  recovered by replaying the same forget; needs an automatic consumer of the queue.
- Finding 4 (CONFIRM, pre-existing, deferred → `issue:a2c948c8af9a`): the runner publishes a page before
  recording `consolidated_into`, so a failure in between orphans a page no drain can find.
- Validation at 63fa2ebbf6: FEAT-889 Validation Contract 128 passed; memory suites unchanged (one pre-existing
  failure, fixed on `dev`).
