---
id: FC-002
query_id: Q021
type: read
intent: "UserMemoryStore: backend (SQLite?), DDL/migrations, upsert/correct/forget, derivative forget, confirmation flow, expiry handling."
executed_at: 2026-12-03T02:01:00Z
duration_ms: 0
parent_id: null
depth: 0
---

# FC-002 — UserMemoryStore: aiosqlite only, inline DDL, hand-rolled schema version 3

## Summary

Source claim PARTLY TRUE: the user store is SQLite-only (`aiosqlite`, WAL, `secure_delete=ON`); there is no
pgvector backend for user memory, so "SQLite/pgvector" in Option A applies only to SQLite here. DDL is one
inline `_SCHEMA` script with four tables (`user_knowledge`, `user_knowledge_events`,
`user_knowledge_suppressions`, `user_derivative_forgets`) plus `user_memory_schema(component, version)`.
Migration is a hand-written step (`_migrate_derivative_forgets`) inside `_configure_locked`; a newer on-disk
version raises. Rows store the full Pydantic record as a JSON `payload` column; only scope, kind, key, status
and validity are real columns. Every mutation is `BEGIN IMMEDIATE` + idempotent replay by `event_id`.
Recall is lexical only (`query_terms` + `searchable_text`): the user plane has NO embeddings.

## Citations

- path: `packages/ai-parrot/src/parrot/memory/user/store.py`
  lines: 38-38
  symbol: `_SCHEMA_VERSION`
  excerpt: |
    _SCHEMA_VERSION = 3

- path: `packages/ai-parrot/src/parrot/memory/user/store.py`
  lines: 54-101
  symbol: `_SCHEMA`
  excerpt: |
    CREATE TABLE IF NOT EXISTS user_memory_schema (component TEXT PRIMARY KEY, version INTEGER NOT NULL);
    CREATE TABLE IF NOT EXISTS user_knowledge (
        knowledge_id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, agent_id TEXT NOT NULL, user_id TEXT NOT NULL,
        kind TEXT NOT NULL, normalized_key TEXT, context_key TEXT NOT NULL, provenance TEXT NOT NULL,
        status TEXT NOT NULL, updated_at TEXT NOT NULL, valid_from TEXT, expires_at TEXT,
        searchable_text TEXT NOT NULL, payload TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS user_knowledge_events (... PRIMARY KEY (tenant_id, agent_id, user_id, event_id));
    CREATE TABLE IF NOT EXISTS user_knowledge_suppressions (... PRIMARY KEY (tenant_id, agent_id, user_id, claim_key));

- path: `packages/ai-parrot/src/parrot/memory/user/store.py`
  lines: 33-37
  symbol: `_ACTIVE_VALID_SELECT`
  excerpt: |
    "SELECT knowledge_id, payload, searchable_text FROM user_knowledge "
    "WHERE tenant_id = ? AND agent_id = ? AND user_id = ? AND status = 'active' "
    "AND (valid_from IS NULL OR valid_from <= ?) AND (expires_at IS NULL OR expires_at > ?)"

- path: `packages/ai-parrot/src/parrot/memory/user/store.py`
  lines: 757-792
  symbol: `UserMemoryStore._configure_locked`
  excerpt: |
    database = await aiosqlite.connect(str(self.path), isolation_level=None, timeout=5.0)
    await database.execute("PRAGMA journal_mode=WAL")
    await database.execute("PRAGMA secure_delete=ON")
    await database.executescript(_SCHEMA)
    if row is not None and int(row[0]) > _SCHEMA_VERSION:
        raise ValueError(f"unsupported user memory schema version: {row[0]}")
    await database.execute("BEGIN IMMEDIATE")
    await self._migrate_derivative_forgets(database)

- path: `packages/ai-parrot/src/parrot/memory/user/store.py`
  lines: 417-507
  symbol: `UserMemoryStore.upsert`
  excerpt: |
    await database.execute("BEGIN IMMEDIATE")
    replay = await self._event_replay(database, identity, command.event_id, command_payload)
    if not await self._evidence_available(command, scope):
        receipt = UserMemoryReceipt(status="ignored")
    suppression = await self._suppression(database, identity, self._candidate_claim_key(candidate))

- path: `packages/ai-parrot/src/parrot/memory/user/store.py`
  lines: 162-227
  symbol: `UserMemoryStore.profile`
  excerpt: |
    terms = query_terms(normalized_query)
    return await self._scan_ranked(identity, terms, limit, self._insert_profile_winner)

- path: `packages/ai-parrot/src/parrot/memory/user/store.py`
  lines: 384-415
  symbol: `UserMemoryStore.list`
  excerpt: |
    """List authorized facts with their status and provenance."""
    "SELECT payload FROM user_knowledge WHERE tenant_id = ? AND agent_id = ? AND user_id = ? "
    "ORDER BY updated_at DESC, knowledge_id DESC LIMIT ?"

- path: `packages/ai-parrot/src/parrot/memory/agent_memory/factory.py`
  lines: 196-216
  symbol: `create_memory_manager`
  excerpt: |
    user_memory_store: UserMemoryStore | None = None
    user_memory_store = UserMemoryStore(path, **user_options)

## Notes

The store shares one SQLite file (`AgentMemoryConfig.storage_path`) with the episodic SQLite backend, each
plane owning its own tables — so new `user_schema*` / `intention*` tables can live in the same file and
join `user_knowledge` in one transaction. Schema bump would be 3 → 4. `asyncdb` is NOT used here (direct
`aiosqlite`), contrary to the repo's "reuse asyncdb" convention — an existing, deliberate exception.
