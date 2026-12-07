# TASK-5952: User store schema version 4 and transaction seam

**Feature**: FEAT-942 — Evolving user memory — confirmation, prospective intentions, deterministic gate and Schema Ledger
**Spec**: `sdd/specs/memory-overlay.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: none
**Assigned-to**: unassigned

---

## Context

Module 1 of the spec (§3 "Module 1: Storage foundation"). Every later module stores its rows in the
existing user-memory SQLite file. This task creates the whole schema-4 DDL at once (intentions,
schemas, schema evidence, gate receipts and the two embedding columns of `user_knowledge`), and adds
the one public seam, `UserMemoryStore.transaction()`. Through it, sibling classes (`IntentionStore`,
`UserConsolidator`, later `SchemaStore`) run SQL on the store's connection under its lock.

The Phase 3 tables (`user_schemas`, `user_schema_evidence`) are created here too, because the spec
gives M1 "every table and column of this feature". They stay empty until Phase 3.

---

## Scope

**Ladder**: R7 · reuses `UserMemoryStore._configure_locked` (`memory/user/store.py:757`), `_rollback` (`:1230`) · est. ~70 LOC

- Bump `_SCHEMA_VERSION` from 3 to 4.
- Add `embedding TEXT` and `embedding_model TEXT` to the `user_knowledge` DDL. Add the four new
  tables and their indexes to `_SCHEMA`, exactly as in spec §2 Data Models.
- Add `_migrate_embedding_columns(database)`, which runs inside the migration transaction of
  `_configure_locked`, right after `_migrate_derivative_forgets`.
- Add the public async context manager `transaction()`.
- Update the existing schema-version assertion in `tests/memory/user/test_forget.py` from 3 to 4.
- Write the M1 tests in `tests/memory/user/test_store.py`.

**NOT in scope**: `resolve_pending` (TASK-5954), the forget-to-schema cascade (Phase 3, M11), any
reader or writer of the new tables (TASK-5955, TASK-5959), and embedding computation (TASK-5959).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/memory/user/store.py` | MODIFY | Schema 4 DDL, embedding-column migration, `transaction()` |
| `packages/ai-parrot/tests/memory/user/test_store.py` | MODIFY | Migration and transaction tests |
| `packages/ai-parrot/tests/memory/user/test_forget.py` | MODIFY | Expect schema version 4 instead of 3 |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
import aiosqlite                                                   # verified: memory/user/store.py:14
from collections.abc import Awaitable, Callable, Sequence          # verified: memory/user/store.py:9 (extend with AsyncIterator)
from parrot.memory.user.store import UserMemoryStore               # verified: memory/user/store.py:118
from parrot.memory.agent_memory.models import MemoryRequestScope   # verified: memory/agent_memory/models.py:89
from parrot.memory.user.models import UserKnowledgeCandidate, UserKnowledgeCommand  # verified: memory/user/models.py:131,186
```
New stdlib imports this task adds to `store.py`: `from contextlib import asynccontextmanager` and
`AsyncIterator` from `collections.abc`.

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/memory/user/store.py
_SCHEMA_VERSION = 3                                                  # line 38
_SCHEMA = f"""..."""                                                 # lines 54-101; user_knowledge 59-74; last table line 100
class UserMemoryStore:                                               # line 118
    self._lock = asyncio.Lock()                                      # line 133 — NOT re-entrant
    self._db: aiosqlite.Connection | None                            # line 132
    async def _close_cursor(cursor: aiosqlite.Cursor) -> None        # line 310 (static)
    async def _configure_locked(self) -> aiosqlite.Connection        # line 757; executescript(_SCHEMA) at 767;
                                                                     #   BEGIN IMMEDIATE at 775; migration call at 777
    async def _migrate_derivative_forgets(self, database) -> None    # line 794 (PRAGMA table_info pattern at 809-815)
    async def _evidence_citers(database) -> dict[...]                # line 848, @staticmethod on line 847
    async def derivative_forget_principals(self) -> tuple[ForgetPrincipal, ...]  # line 674
    async def _rollback(self, database: aiosqlite.Connection) -> None # line 1230

# packages/ai-parrot/tests/memory/user/test_forget.py
#   line 261: assert await _table_rows(path, "user_memory_schema") == [("user_knowledge", 3)]
#   _table_rows(path, table) helper: line 56
```

### Does NOT Exist
- ~~`UserMemoryStore.transaction`~~: this task creates it (`grep -n "def transaction" memory/user/store.py` → 0).
- ~~`embedding` / `embedding_model` columns, `user_intentions`, `user_schemas`, `user_schema_evidence`, `memory_gate_receipts`~~: none exist in `_SCHEMA`.
- ~~a re-entrant store lock~~: `asyncio.Lock`. Calling `upsert`/`forget`/`list` inside `transaction()` deadlocks.
- ~~`UserKnowledge.embedding`~~: the vector lives only in the SQL column. The `UserKnowledge` model (`extra="forbid"`) is unchanged.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/memory/user/store.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/memory/user/test_store.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/memory/user/test_forget.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/memory/user/store.py#UserMemoryStore",
    "sym:packages/ai-parrot/src/parrot/memory/user/store.py#UserMemoryStore._configure_locked",
    "sym:packages/ai-parrot/src/parrot/memory/user/store.py#UserMemoryStore._migrate_derivative_forgets",
    "sym:packages/ai-parrot/src/parrot/memory/user/store.py#UserMemoryStore._rollback",
    "sym:packages/ai-parrot/src/parrot/memory/user/store.py#UserMemoryStore._close_cursor"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- `executescript(_SCHEMA)` runs before the migration. `CREATE TABLE IF NOT EXISTS user_knowledge`
  is a no-op on an old file, so the two columns reach schema-3 files only through
  `_migrate_embedding_columns`. Never add an index on the new columns to `_SCHEMA`: it would fail
  on a schema-3 file before the migration has run.
- The migration is idempotent and runs under the existing `BEGIN IMMEDIATE`, so concurrent openers
  migrate once.
- `transaction()` holds `self._lock` for its whole block. Document that no public store method may be
  called inside it (spec §7 "The store lock is not re-entrant").
- Async-only; `self.logger`, never `print`.

### References in Codebase
- `memory/user/store.py:794-815`: the `PRAGMA table_info` + idempotent migration pattern to copy.
- `memory/user/store.py:531-578`: the `BEGIN IMMEDIATE` / `COMMIT` / `_rollback` shape that `transaction()` wraps.

---

## Implementation Blueprint

### Steps (in order)
1. Extend the `collections.abc` import and add `asynccontextmanager`. *Why*: `transaction()` is an async context manager.
2. Set `_SCHEMA_VERSION = 4`. *Why*: `_configure_locked` rejects files newer than this constant and stamps it after migration.
3. Add the two columns to the `user_knowledge` DDL and the four tables after the `user_derivative_forgets` line. *Why*: fresh files get schema 4 directly.
4. Call `_migrate_embedding_columns` after `_migrate_derivative_forgets` and define it before `_evidence_citers`. *Why*: schema-3 files gain the columns inside the same migration transaction.
5. Insert `transaction()` before `derivative_forget_principals`. *Why*: it is the one seam later modules use. Placing it there keeps the public lifecycle methods together.
6. Change the schema assertion in `test_forget.py` to 4, then write the two new tests in `test_store.py`. *Why*: AC1, and the existing suite must stay green.

### `packages/ai-parrot/src/parrot/memory/user/store.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'from collections.abc import Awaitable, Callable, Sequence' memory/user/store.py)
# REPLACE line 9
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from contextlib import asynccontextmanager

# occurrences: 1 (verified: grep -c '_SCHEMA_VERSION = 3' memory/user/store.py)
# REPLACE line 38
_SCHEMA_VERSION = 4

# occurrences: 1 (verified: grep -c '    searchable_text TEXT NOT NULL,' memory/user/store.py)
# AFTER — insert below `    searchable_text TEXT NOT NULL,` (verified: memory/user/store.py:72)
    embedding TEXT,
    embedding_model TEXT,

# occurrences: 1 (verified: grep -c 'CREATE TABLE IF NOT EXISTS user_derivative_forgets {_DERIVATIVE_FORGETS_COLUMNS};' memory/user/store.py)
# AFTER — insert below that line (verified: memory/user/store.py:100), still inside the _SCHEMA f-string
CREATE TABLE IF NOT EXISTS user_intentions (
    intention_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL, agent_id TEXT NOT NULL, user_id TEXT NOT NULL,
    due_at TEXT NOT NULL, expires_at TEXT NOT NULL, updated_at TEXT NOT NULL,
    payload TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_user_intentions_scope_due
    ON user_intentions (tenant_id, agent_id, user_id, due_at);
CREATE TABLE IF NOT EXISTS user_schemas (
    schema_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL, agent_id TEXT NOT NULL, user_id TEXT NOT NULL,
    status TEXT NOT NULL, context_key TEXT NOT NULL, updated_at TEXT NOT NULL,
    payload TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_user_schemas_scope_status
    ON user_schemas (tenant_id, agent_id, user_id, status);
CREATE TABLE IF NOT EXISTS user_schema_evidence (
    schema_id TEXT NOT NULL, knowledge_id TEXT NOT NULL,
    PRIMARY KEY (schema_id, knowledge_id)
);
CREATE INDEX IF NOT EXISTS idx_user_schema_evidence_knowledge
    ON user_schema_evidence (knowledge_id);
CREATE TABLE IF NOT EXISTS memory_gate_receipts (
    tenant_id TEXT NOT NULL, agent_id TEXT NOT NULL, user_id TEXT NOT NULL,
    run_id TEXT NOT NULL, stage TEXT NOT NULL, reason TEXT NOT NULL,
    counts TEXT NOT NULL, created_at TEXT NOT NULL,
    PRIMARY KEY (tenant_id, agent_id, user_id, run_id, stage)
);

# occurrences: 1 (verified: grep -c '                await self._migrate_derivative_forgets(database)' memory/user/store.py)
# AFTER — insert below that line (verified: memory/user/store.py:777)
                await self._migrate_embedding_columns(database)

# occurrences: 1 (verified: grep -c '    async def derivative_forget_principals(self) -> tuple\[ForgetPrincipal, ...\]:' memory/user/store.py)
# BEFORE — insert above `    async def derivative_forget_principals(self) -> tuple[ForgetPrincipal, ...]:` (verified: memory/user/store.py:674)
    @asynccontextmanager
    async def transaction(self) -> AsyncIterator[aiosqlite.Connection]:
        """Yield the configured connection inside ``BEGIN IMMEDIATE`` under the lifecycle lock.

        Commits on normal exit and rolls back (via ``_rollback``) on any ``BaseException``.
        The lock is not re-entrant: a caller must never invoke another public method of this
        store inside the block.

        Yields:
            The store's open connection, inside an immediate transaction.
        """
        async with self._lock:
            database = await self._configure_locked()
            await database.execute("BEGIN IMMEDIATE")
            try:
                yield database
                await database.execute("COMMIT")
            except BaseException:
                await self._rollback(database)
                raise

# occurrences: 1 (verified: grep -c '    async def _evidence_citers(database: aiosqlite.Connection)' memory/user/store.py)
# BEFORE — insert above the `    @staticmethod` line (verified: memory/user/store.py:847) that decorates
#          `    async def _evidence_citers(database: aiosqlite.Connection) -> ...` (line 848)
    async def _migrate_embedding_columns(self, database: aiosqlite.Connection) -> None:
        """Add ``embedding`` and ``embedding_model`` to ``user_knowledge`` when a schema-3 file lacks them.

        Runs inside the caller's migration transaction, idempotent (checks ``PRAGMA table_info``).

        Args:
            database: Connection holding an immediate transaction.
        """
        cursor = await database.execute("PRAGMA table_info(user_knowledge)")
        try:
            columns = {str(row[1]) for row in await cursor.fetchall()}
        finally:
            await self._close_cursor(cursor)
        for column in ("embedding", "embedding_model"):
            if column not in columns:
                await database.execute(f"ALTER TABLE user_knowledge ADD COLUMN {column} TEXT")
```
**Why this shape**: the DDL is copied verbatim from spec §2 so every later task can rely on exact
table and column names. `transaction()` wraps the transaction shape `correct`/`forget` already use, so
a sibling class gets the same commit/rollback/cancellation semantics. The migration copies
`_migrate_derivative_forgets`' idempotency check. Do not change `_insert_knowledge`: the new columns
are nullable and stay `NULL` until TASK-5959 writes vectors.

### `packages/ai-parrot/tests/memory/user/test_forget.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c '== \[("user_knowledge", 3)\]' tests/memory/user/test_forget.py)
# REPLACE line 261
        assert await _table_rows(path, "user_memory_schema") == [("user_knowledge", 4)]
```
**Why**: reopening any file now stamps version 4. The rest of that migration test is unchanged.

### `packages/ai-parrot/tests/memory/user/test_store.py` (MODIFY)
```python
# APPEND at end of file; reuse the module's _scope/_candidate/_upsert helpers (lines 13-55)

async def test_schema3_file_migrates_to_4(tmp_path: Path) -> None:
    """A schema-3 file gains the columns and tables; the version row is 4; data is preserved."""
    path = tmp_path / "memory.sqlite3"
    # FILL IN: open a store, upsert one explicit fact, close. Then, with aiosqlite, turn the file
    #   into schema 3: ALTER TABLE user_knowledge DROP COLUMN embedding / embedding_model, DROP the four
    #   new tables, UPDATE user_memory_schema SET version = 3. Reopen twice and assert the columns exist
    #   (PRAGMA table_info), the four tables exist (sqlite_master), the version row is
    #   ("user_knowledge", 4), and the fact is still returned by store.list — bounded by AC1


async def test_transaction_rolls_back_on_error(tmp_path: Path) -> None:
    """An exception inside ``transaction()`` leaves no partial write."""
    # FILL IN: inside `async with store.transaction() as db:` insert a memory_gate_receipts row, then
    #   raise RuntimeError; assert pytest.raises catches it and the table is empty afterwards; a second
    #   block without an error commits its row — bounded by M1 transaction docstring
```

### FILL IN checklist
- [ ] `test_store.py::test_schema3_file_migrates_to_4`: downgrade recipe and assertions (AC1, including "a schema-4 database opens unchanged" on the second reopen).
- [ ] `test_store.py::test_transaction_rolls_back_on_error`: rollback and commit paths.

---

## Acceptance Criteria

- [ ] AC1: a schema-3 database opens as schema 4 with its data intact; a schema-4 database opens unchanged.
- [ ] `UserMemoryStore.transaction()` commits on normal exit and rolls back on any exception.
- [ ] Existing user-memory tests still pass (`test_store.py`, `test_forget.py`).
- [ ] `ruff check` is clean on the modified files.

## Validation Commands

- `pytest packages/ai-parrot/tests/memory/user/test_store.py -q`
- `pytest packages/ai-parrot/tests/memory/user/test_forget.py -q`

---

## Test Specification

| Test | Asserts |
|---|---|
| `user/test_store.py::test_schema3_file_migrates_to_4` | Columns and tables added, version row 4, data preserved, idempotent reopen |
| `user/test_store.py::test_transaction_rolls_back_on_error` | No partial write after an exception; commit on normal exit |

---

## Agent Instructions

1. **Work in the feature worktree**: never on `base_branch`
   (`parrot sdd worktree ensure --slug memory-overlay --feature-id FEAT-942`).
2. **Read the spec** at `sdd/specs/memory-overlay.spec.md` (§2 Data Models, §3 Module 1, §7).
3. **Check dependencies**: none.
4. **Verify the Codebase Contract** before writing any code; re-run each `grep -c` above.
5. **Update status** in `sdd/tasks/index/memory-overlay.json` to `"in-progress"`.
6. **Implement** from the blueprint, completing every `# FILL IN:` marker.
7. **Verify**: run the Validation Commands with `PYTHONPATH=packages/ai-parrot/src`.
8. **Commit the code**: stage only the files listed above.
9. **Close the task** with `scripts/sdd/close_task.sh TASK-5952 memory-overlay verified` from the worktree.
10. **Fill in the Completion Note**, then commit the SDD state.

---

## Completion Note


- Task: TASK-5952
- Feature: memory-overlay
- Implementation SHA: 00533b888e9e639baaa62c60bf57b509db35679c
- Closed at (UTC): 2026-12-03T18:18:30+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-terra · Backend: codex · Model: gpt-5.6-terra · Attempts: 1 · Duration: 235.5s · Tokens: n/a |
