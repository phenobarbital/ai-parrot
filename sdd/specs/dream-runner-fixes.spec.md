---
type: feature
base_branch: dev
projects: [memory]
tags: [dream, privacy, recovery]
e2e:
  policy: none
docs:
  policy: none
---

# Feature Specification: Dream runner publication recovery and fair retries

**Feature ID**: FEAT-944
**Date**: 2026-12-03
**Author**: Codex
**Status**: approved

Approval scope: the user invoked sdd-fix for the exact two-issue group and resumed after base reconciliation.

## 1. Motivation & Business Requirements

Resolve issue:a2c948c8af9a and issue:c20d53e0508c only. The runner currently publishes before
recording source linkage, leaving an unremovable page if final marking fails. Old rejected or failed
groups also repeatedly occupy max_groups_per_cycle, starving fresh knowledge.

Goals: durable provenance before publication; complete forgotten derivation deletion across retries;
bounded, fair attempts across cycles and restarts; preserve collectability and the watermark contract.
Non-goals: new scheduling services, backend protocol redesign, org-wide forget propagation, pagination
beyond the existing 5000-episode collection bound, and recovery of pre-existing unlinked pages.

## 2. Architectural Design

Record a write-ahead list of deterministic intended page IDs in each source episode's metadata under
`consolidation_pending` before any call to BrainStore.remember. The list preserves every previous intent:
a process may have published and failed before final marking, then retry with a different LLM title.
Require each metadata write to report one updated episode. Missing support, a partial write, or an
exception prevents publication. Intent alone does not make an episode consolidated or ineligible.
After publication retain intents and require mark_consolidated to update the entire group before
counting success. This is conservative provenance, not a transaction spanning two databases.

BrainStore.page_id_for shares the existing title/category normalization and hash with remember.
BrainService forget paths remove the union of pending and consolidated page IDs. A drain acknowledges
an episode only once every derived ID is deleted or absent. Partial deletion remains retryable. SQLite's
forgotten derivation query includes nonempty pending lists, without schema changes. The scheduler's
existing cycle/drain lock remains the concurrency boundary; no new lock is introduced.

Before distillation, persist `dream_attempted_at` (UTC ISO timestamp) for all group episodes. Stable-sort
groups by their least recent attempt before applying the existing cap. Unattempted episodes sort first;
then retries rotate oldest-attempt first. Fresh members make a mixed group fresh. Invalid or naive
metadata timestamps count as unattempted. Persist before invoking the LLM so failures, rejection and
interruptions yield priority on subsequent cycles. Do not remove attempted episodes from collection;
continue holding the watermark for every unprocessed group. Never exceed the configured attempt cap.

## 3. Module Breakdown

### M1: Publication recovery
Paths: dream/runner.py, dream/brain.py, dream/service.py, episodic/backends/sqlite.py and test_runner_recovery.py
under the verified package roots below. Add BrainStore.page_id_for(text: str, title: str | None = None,
category: str = "note") -> str as a static pure helper. Add private service helper
_derived_page_ids(episode: EpisodicMemory) -> list[str]. Modify existing run_cycle, remember,
forget_derived, _drain_tenant and get_forgotten_derivations. No other public API changes.

### M2: Fair retries
Paths: dream/runner.py and test_runner_fairness.py. Add private static
_attempt_order(group: list[EpisodicMemory]) -> datetime and persist attempts before distillation.
Depends on M1 because both modify run_cycle. No dependencies or configuration additions.

## 4. Test Specification

- Inject exceptions/short writes before publication: no page is written and watermark is unchanged.
- Publish then fail final marking; close and reopen SQLite, forget the episode, and drain the page.
- Repeat interrupted publication with different titles; forget removes every ID.
- Simulate one deletion failure among multiple IDs; acknowledge only after every deletion succeeds.
- Check ID parity for whitespace titles, default titles and low-confidence category coercion.
- Reject or fail the oldest group at cap one; a fresh group progresses next cycle, including restart.
- Retry groups once fresh work is exhausted; rotate multiple failing groups; retain pending watermark.
- Attempt metadata failure must stop before an LLM call and publication.
- Retain existing privacy, tenant scoping, scheduler and eligibility regression coverage.

### Validation Contract

tests:
- packages/ai-parrot/tests/memory/dream/test_runner_recovery.py
- packages/ai-parrot/tests/memory/dream/test_runner_fairness.py
- packages/ai-parrot/tests/memory/dream/test_runner_privacy.py
- packages/ai-parrot/tests/memory/dream/test_service.py
- packages/ai-parrot/tests/memory/dream/test_eligibility.py
- packages/ai-parrot/tests/memory/dream/test_scope.py
- packages/ai-parrot/tests/memory/dream/test_lease.py
markers: none

## 5. Acceptance Criteria

- Every published page ID is durably attached to every source before publication, including retry IDs.
- Forgetting after interrupted publication removes every derived page; partial deletions are retryable.
- Fresh eligible groups progress despite older failed or privacy-rejected groups at cap one.
- Retry selection survives runner/store restart, remains bounded and preserves watermark/eligibility.
- Declared tests and changed-file Ruff/Black checks pass, with no new dependencies.

## 6. Codebase Contract

Verified imports: `hashlib`, `datetime.UTC`, `datetime.datetime`, `datetime.timedelta`, `typing.Any`,
`pytest`, `pathlib.Path`, `parrot.memory.dream` exports BrainStore, BrainService, DreamConfig,
DreamCycleRunner, DreamState, DistilledKnowledge; `parrot.memory.episodic.backends.sqlite.SQLiteEpisodeBackend`;
`parrot.memory.episodic.models` EpisodicMemory, MemoryNamespace, EpisodeCategory, EpisodeOutcome;
`parrot.memory.episodic.store.EpisodicMemoryStore`.

- DreamCycleRunner.run_cycle(state) is async, returns DreamCycleReport and mutates state.
- BrainStore.remember(text, title=None, category="note", related_pages=None) returns dict with page_id.
- EpisodicMemoryStore.mark_consolidated(episode_ids: list[str], page_id: str) -> int is async.
- SQLiteEpisodeBackend.update_metadata(episode_ids: list[str], patch: dict[str, Any]) -> int is async.
- SQLiteEpisodeBackend.configure()/close() are async; constructor accepts path: Path.
- BrainStore.remove_pages(page_ids) returns handled and failed ID lists; absent pages count as handled.
- BrainService._drain_tenant(tenant_id: str, limit: int) -> list[str] is async.
- Does NOT Exist: a cross-store transaction; a generic public store metadata-patch method; pending derivation query support before this change.

### Edit Sites

| File | Action | Verbatim anchor | Occurrences |
|---|---|---|---|
| `packages/ai-parrot/src/parrot/memory/dream/runner.py` | MODIFY | `async def run_cycle(self, state: DreamState) -> DreamCycleReport:` | 1 |
| `packages/ai-parrot/src/parrot/memory/dream/brain.py` | MODIFY | `async def remember(` | 1 |
| `packages/ai-parrot/src/parrot/memory/dream/service.py` | MODIFY | `async def _drain_tenant(self, tenant_id: str, limit: int) -> list[str]:` | 1 |
| `packages/ai-parrot/src/parrot/memory/episodic/backends/sqlite.py` | MODIFY | `async def get_forgotten_derivations(` | 1 |
| `packages/ai-parrot/tests/memory/dream/test_runner_recovery.py` | CREATE | New test module | 0 |
| `packages/ai-parrot/tests/memory/dream/test_runner_fairness.py` | CREATE | New test module | 0 |

## 7. Implementation Notes & Constraints

Only installed stdlib/pytest/aiosqlite stack is used. Preserve async I/O and metadata merge semantics.
Pending IDs are conservative and intentionally retained: clearing them after successful marking can
lose an earlier publication with a different title. Fail closed if provenance cannot be persisted.
Attempt ordering is best-effort fairness within the existing bounded collection window, not a new queue.
The existing scheduler serializes run_cycle and drain; direct low-level concurrent calls are outside that contract.

## 8. Open Questions

None. Retry order is least-recent-attempt, with fresh work first; failed groups remain retryable.

## 9. Worktree Strategy

Branch feat-FEAT-944-dream-runner-fixes provisioned by parrot sdd worktree ensure from origin/dev.
Two tasks serialize overlapping runner edits. Tests use the shared venv with worktree PYTHONPATH.
Logs remain in the main checkout artifacts/logs/FEAT-944. Required fresh feature review follows implementation.

## 10. Documentation

Policy none: internal bug fixes; method docstrings and tests document metadata and recovery behavior.
