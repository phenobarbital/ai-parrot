---
id: F017
query_id: Q001
type: wiki_page
intent: "Orient on the user-memory plane and get the API outline of UserMemoryStore (Q001 + Q002)."
executed_at: 2026-12-03T02:00:00Z
duration_ms: 0
parent_id: null
depth: 0
lane_ids: [FW-001]
---

# F017 — UserMemoryStore: SQLite-owned tables, upsert/correct/forget, derivative-forget queue; no confirm/expire/aggregate API

## Summary

Wiki page `file:packages/ai-parrot/src/parrot/memory/user/store.py` (query score 1.00 on its symbols) describes the store as "Scoped user knowledge in independent tables of the configured SQLite database" built directly on `aiosqlite`. Public surface: `configure/close`, `profile`, `recall`, `list`, `upsert`, `correct`, `forget`, plus the derivative-forget queue (`derivative_forget_principals`, `derivative_forgets`, `complete_derivative_forgets`). Migration is in-store (`_configure_locked`, `_migrate_derivative_forgets` for schema 2→3). The outline shows NO public `confirm`, no expiry sweeper, no hook/observer API and no aggregate/schema table — the source's "hooks de soporte y cascada" and "confirmación" would be new surface.

## Citations

- path: `packages/ai-parrot/src/parrot/memory/user/store.py`
  lines: wiki outline (no line numbers on the page)
  symbol: `UserMemoryStore`
  excerpt: |
    class UserMemoryStore: Manage revisioned cross-session facts without constructing an episodic store.
        def upsert(self, command): Apply an idempotent CAS candidate, keeping inference pending.
        def correct(self, command): Keep superseded history while making the latest valid explicit correction active.
        def forget(self, command): Delete a fact, suppress stale replay, and retain derivative invalidation work.

- path: `packages/ai-parrot/src/parrot/memory/user/store.py`
  lines: wiki outline
  symbol: `UserMemoryStore.derivative_forgets`
  excerpt: |
    def derivative_forget_principals(self): Return every principal with derived-page invalidations still queued.
    def derivative_forgets(self, principal): Return the source episodes this principal's committed forgets queued ...
    def complete_derivative_forgets(self, principal, episode_ids): Drop this principal's queued derived-page invalidations once they were handled.

- path: `packages/ai-parrot/src/parrot/memory/user/store.py`
  lines: wiki outline
  symbol: `UserMemoryStore._configure_locked`
  excerpt: |
    def _configure_locked(self): Open and migrate the user-owned schema while the lifecycle lock is held.
    def _migrate_derivative_forgets(self, database): Give each schema-2 derived-page invalidation the principals that queued it, inside the caller's transaction.

- path: `packages/ai-parrot/src/parrot/memory/user/store.py`
  lines: wiki outline
  symbol: `UserMemoryStore._evidence_available`
  excerpt: |
    def _evidence_available(self, command, scope): Fail closed for malformed, cross-scope, tombstoned, or tenant-mismatched ChatStorage evidence.
    def _suppression(self, database, identity, claim_key): Return hashed blocked evidence for a suppressed claim.

## Notes

- Wiki ids: `file:packages/ai-parrot/src/parrot/memory/user/store.py`; symbols `...#UserMemoryStore._insert_recall_winner` (1.00), `..._insert_profile_winner` (0.94), `..._knowledge_by_id` (0.59).
- Imports `EVENT_REF_PREFIX`, `ChatStorageEvidenceRef`, `response_episode_id` from `parrot.memory.agent_memory.models`, and `query_terms` from `parrot.memory.lexical` (recall is lexical, not vector).
- [cross-lane: type=read, intent=confirm in store.py how a `pending` (inferred) record becomes `active` — is there any confirmation path besides an explicit `correct`/re-`upsert`? and how `expires_at` is enforced (read-time filter only?)]
- [cross-lane: type=grep, intent=PRAGMA user_version / schema number in user/store.py to know the next migration number (wiki says schema 3 is current)]
