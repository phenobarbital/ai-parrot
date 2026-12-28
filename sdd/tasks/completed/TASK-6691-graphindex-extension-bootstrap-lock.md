# TASK-6691: GraphIndex extension bootstrap takes one database-wide lock and reports failures

**Feature**: FEAT-1062 — GraphIndex Postgres extension bootstrap is race-safe across tenants
**Spec**: `sdd/specs/graphindex-pg-schema-fixes.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: none
**Assigned-to**: unassigned
**Discovered-from**: `issue:7186647f01ef` (ledger, severity major) — "pg_schema.ensure_schema: CREATE EXTENSION runs outside the per-schema advisory lock"
**Discovered-from**: `issue:5434d346ef14` (ledger, severity minor) — "pg_schema._ensure_extensions: except asyncpg.PostgresError raises NameError (asyncpg is a TYPE_CHECKING-only import)"

---

## Context

`pg_schema._ensure_extensions` runs `CREATE EXTENSION IF NOT EXISTS` for `vector`, `btree_gist` and `pg_trgm` with
no lock. `ensure_schema()` calls it before its per-schema lock, and `create_pg_pool()` calls it on a bootstrap
connection. The statement is not atomic, so two tenants whose first uses overlap on a fresh database can fail with a
unique violation on `pg_extension_name_index` (`issue:7186647f01ef`). That failure, and every other extension
failure, then surfaces as `NameError: name 'asyncpg' is not defined`: `asyncpg` is a `TYPE_CHECKING`-only import, and
the handler at `pg_schema.py:398` names it (`issue:5434d346ef14`). This task implements spec §2 Overview steps 1–4
(spec Module 1, code and tests).

---

## Scope

**Ladder**: R7 · reuses the session advisory-lock statements (pg_schema.py:455, :479), the local `import asyncpg` (pg_schema.py:564), `asyncpg.exceptions.UniqueViolationError` (pyproject.toml:305) · est. 25 LOC

- Add the module constant `_EXTENSIONS_LOCK_KEY = "parrot-graphindex:extensions"` below `_REQUIRED_EXTENSIONS`.
- Rewrite `_ensure_extensions`: import `asyncpg` locally; take `pg_advisory_lock(hashtext($1))` with the key before the
  loop and release it with `pg_advisory_unlock(hashtext($1))` in `finally`; run each `CREATE EXTENSION` once more on
  `UniqueViolationError`; turn any other (or a second) `asyncpg.PostgresError` into the existing `RuntimeError`,
  `from exc`. Replace the docstring with the spec's Interface Skeleton docstring.
- Create `test_pg_schema_extensions.py` with the 8 tests of spec §4 Unit Tests, on a fake server (no database).

**NOT in scope**: `ensure_schema()` and `create_pg_pool()` code (both stay as they are); other modules that create
`vector`; a fast path that reads `pg_extension`; a live-Postgres test; the wiki page (TASK-6692).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/graphindex/pg_schema.py` | MODIFY | `_EXTENSIONS_LOCK_KEY` and the rewritten `_ensure_extensions` |
| `packages/ai-parrot/tests/knowledge/graphindex/test_pg_schema_extensions.py` | CREATE | Fake server, connection and pool; the 8 unit tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
import asyncpg  # verified: local import at packages/ai-parrot/src/parrot/knowledge/graphindex/pg_schema.py:564; TYPE_CHECKING-only at :22-23
from asyncpg.exceptions import InsufficientPrivilegeError, UniqueViolationError  # verified in the shared venv: both subclass asyncpg.PostgresError; both accept a message argument
from parrot.knowledge.graphindex import pg_schema  # tests — verified: packages/ai-parrot/tests/knowledge/graphindex/test_pg_schema.py:11
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/knowledge/graphindex/pg_schema.py
def validate_schema_name(schema: str) -> None:  # line 35 — ValueError unless ^[a-z_][a-z0-9_]*$ (line 32)
_REQUIRED_EXTENSIONS = ("vector", "btree_gist", "pg_trgm")  # line 219
async def _ensure_extensions(conn: asyncpg.Connection) -> None:  # lines 384-404 — loop :395, except asyncpg.PostgresError :398, RuntimeError message :399-404
async def _migrate(conn: asyncpg.Connection, schema: str) -> None:  # line 407 — await conn.fetch(sql, schema, table), then conn.execute("ALTER TABLE ...")
async def ensure_schema(pool: asyncpg.Pool, schema: str = DEFAULT_PG_SCHEMA) -> None:  # line 429
    # async with pool.acquire() as conn (:447); await _ensure_extensions(conn) (:448);
    # await conn.execute("SELECT pg_advisory_lock(hashtext($1))", schema) (:455); async with conn.transaction() (:457);
    # await conn.execute(_ddl(schema)); await _migrate(conn, schema); index DDL; meta upsert with PG_SCHEMA_VERSION;
    # finally: await conn.execute("SELECT pg_advisory_unlock(hashtext($1))", schema) (:479)
async def create_pg_pool(dsn: Optional[str] = None, *, schema: str = DEFAULT_PG_SCHEMA, min_size: int = 1, max_size: int = 10, **kwargs: Any) -> asyncpg.Pool:  # line 527
    # validate_schema_name(schema); resolve_pg_settings(dsn=dsn).dsn; import asyncpg (:564);
    # from pgvector.asyncpg import register_vector (:565); bootstrap_conn = await asyncpg.connect(dsn=resolved_dsn) (:575);
    # await _ensure_extensions(bootstrap_conn) (:577); finally: await bootstrap_conn.close() (:579);
    # return await asyncpg.create_pool(dsn=..., min_size=..., max_size=..., init=_init, **kwargs) (:585)
```

### Does NOT Exist
- ~~A module-level runtime `asyncpg` in `pg_schema`~~: it is imported only under `TYPE_CHECKING` (`:22-23`). Do not add a
  module-level import: `test_pg_schema_import_clean.py` forbids it. Import it inside `_ensure_extensions`.
- ~~A shared advisory-lock helper~~ (`rg -n "def \w*advisory\w*\(" packages/ --glob '*.py'`): write the two statements
  inline, as `ensure_schema()` does. `parrot/migrations/runner.py:90` is private to the migration runner.
- ~~`_EXTENSIONS_LOCK_KEY`~~ before this task: you add it.
- ~~A Postgres fixture usable without a server~~: `test_pg_schema.py` fixtures need a reachable database
  (`ConnectionRefusedError` here). The new tests use the fakes of the blueprint and no database.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/knowledge/graphindex/pg_schema.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/knowledge/graphindex/test_pg_schema_extensions.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/knowledge/graphindex/pg_schema.py#_ensure_extensions",
    "sym:packages/ai-parrot/src/parrot/knowledge/graphindex/pg_schema.py#ensure_schema",
    "sym:packages/ai-parrot/src/parrot/knowledge/graphindex/pg_schema.py#create_pg_pool",
    "sym:packages/ai-parrot/src/parrot/knowledge/graphindex/pg_schema.py#validate_schema_name"
  ]
}
```

---

## Implementation Notes

### Pattern to Follow
- The lock and unlock statements are written exactly as in `ensure_schema()` (`:455`, `:479`): the key is bound as
  `$1`, never spliced into the SQL, and the unlock runs in `finally`.
- The local `import asyncpg` follows `create_pg_pool()` (`:564`).

### Key Constraints
- Release the extension lock before returning. `ensure_schema()` takes its per-schema lock afterwards, and holding both
  would allow a lock-order deadlock (spec §2 step 2, AC5).
- Keep the `RuntimeError` message text of `:400-403` unchanged.
- Errors of the lock and unlock statements propagate unchanged; do not wrap them.
- Google-style docstrings, type hints, 120 columns; no `print`.
- **Worktree imports**: `packages/ai-parrot/tests/knowledge/graphindex/conftest.py` puts the main checkout's
  `packages/ai-parrot/src` first on `sys.path` when that path is not already on it. Run the tests with
  `PYTHONPATH=packages/ai-parrot/src` from the worktree root, and confirm inside the pytest run (for example a temporary
  `print(pg_schema.__file__)` under `-s`, removed before committing) that `pg_schema` is the worktree's file.

### References in Codebase
- `packages/ai-parrot/src/parrot/knowledge/ontology/vocabulary/pg_schema.py:167`: the ontology schema serialises its own
  `CREATE EXTENSION` under a per-schema transaction lock (not changed here).

---

## Implementation Blueprint

### Steps (in order)
1. Add `_EXTENSIONS_LOCK_KEY` below `_REQUIRED_EXTENSIONS`. *Why*: one fixed key for the whole database (spec §2 step 1);
   the `:` keeps it from ever equalling a schema name.
2. Replace `_ensure_extensions` (`:384-404`) with the blueprint body. *Why*: G1, G2; the lock covers both callers because
   both go through this function.
3. Create the test file from the two blocks below and complete the FILL IN tests. *Why*: AC1–AC5.
4. Run the Validation Commands, then the regression command in Acceptance Criteria. *Why*: AC6, AC8.

### `packages/ai-parrot/src/parrot/knowledge/graphindex/pg_schema.py` (MODIFY) — the lock key
```python
# occurrences: 1 (verified: grep -c '^_REQUIRED_EXTENSIONS = ("vector", "btree_gist", "pg_trgm")' pg_schema.py)
# AFTER — insert below `_REQUIRED_EXTENSIONS = ("vector", "btree_gist", "pg_trgm")` (verified: pg_schema.py:219),
# one blank line before it; keep two blank lines before `def _ddl(schema: str) -> str:` (:222)

#: Key of the session-level advisory lock that serialises CREATE EXTENSION across every GraphIndex schema of one
#: database. It contains ":", which validate_schema_name() rejects, so it never equals a schema name, the input of
#: the per-schema lock key in ensure_schema().
_EXTENSIONS_LOCK_KEY = "parrot-graphindex:extensions"
```
**Why**: a module constant lets the tests assert the exact key bound to the lock statements.

### `packages/ai-parrot/src/parrot/knowledge/graphindex/pg_schema.py` (MODIFY) — `_ensure_extensions`
```python
# occurrences: 1 (verified: grep -c 'async def _ensure_extensions(conn: asyncpg.Connection) -> None:' pg_schema.py)
# REPLACE the whole function, pg_schema.py:384-404 (signature line through `            ) from exc`)
async def _ensure_extensions(conn: asyncpg.Connection) -> None:
    # FILL IN: the docstring of the spec's Interface Skeleton (spec §3 Module 1), verbatim — bounded by spec §3
    import asyncpg

    await conn.execute("SELECT pg_advisory_lock(hashtext($1))", _EXTENSIONS_LOCK_KEY)
    try:
        for ext in _REQUIRED_EXTENSIONS:
            statement = f"CREATE EXTENSION IF NOT EXISTS {ext}"
            try:
                try:
                    await conn.execute(statement)
                except asyncpg.exceptions.UniqueViolationError:
                    # A session that does not take this lock committed the same extension meanwhile; on the second
                    # run IF NOT EXISTS sees it. A second unique violation falls through to the handler below.
                    await conn.execute(statement)
            except asyncpg.PostgresError as exc:
                raise RuntimeError(
                    f"GraphIndex Postgres backend requires the '{ext}' extension, "
                    f"but it could not be created ({exc}). Install/enable "
                    f"'{ext}' on the target Postgres server (superuser or "
                    f"CREATE privilege on extensions may be required)."
                ) from exc
    finally:
        await conn.execute("SELECT pg_advisory_unlock(hashtext($1))", _EXTENSIONS_LOCK_KEY)
```
**Why**: the local import makes the `except` clauses resolve at runtime (`issue:5434d346ef14`) without importing
`asyncpg` at module import time (AC6). The nested `try` keeps one retry and still maps the second failure, or any other
`PostgresError`, to the documented `RuntimeError` (AC3, AC4). The `finally` releases the lock on every path (AC1).

### `packages/ai-parrot/tests/knowledge/graphindex/test_pg_schema_extensions.py` (CREATE) — fakes
```python
"""Database-free tests for the GraphIndex extension bootstrap lock (FEAT-1062).

A fake server stands in for Postgres: one asyncio.Lock per advisory key, and a CREATE EXTENSION IF NOT EXISTS that is
not atomic, like the real statement (check, yield, insert).
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import asyncpg
import pytest

from parrot.knowledge.graphindex import pg_schema

_LOCK = "SELECT pg_advisory_lock(hashtext($1))"
_UNLOCK = "SELECT pg_advisory_unlock(hashtext($1))"
_CREATE = "CREATE EXTENSION IF NOT EXISTS "
_KEY = pg_schema._EXTENSIONS_LOCK_KEY


class FakeServer:
    """Shared state of one fake database: installed extensions and one asyncio.Lock per advisory key."""

    def __init__(self) -> None:
        self.extensions: set[str] = set()
        self.created: list[str] = []
        self.violations = 0
        self._locks: dict[str, asyncio.Lock] = {}

    def lock_for(self, key: str) -> asyncio.Lock:
        return self._locks.setdefault(key, asyncio.Lock())


class FakeConnection:
    """Records (sql, args); runs advisory locks and a non-atomic CREATE EXTENSION IF NOT EXISTS on a FakeServer."""

    def __init__(self, server: FakeServer, fail: dict[str, list[Exception]] | None = None) -> None:
        self.server = server
        self.log: list[tuple[str, tuple[Any, ...]]] = []
        self.closed = False
        self._fail = fail or {}

    async def execute(self, sql: str, *args: Any) -> str:
        self.log.append((sql, args))
        if sql == _LOCK:
            await self.server.lock_for(args[0]).acquire()
        elif sql == _UNLOCK:
            self.server.lock_for(args[0]).release()
        elif sql.startswith(_CREATE):
            name = sql[len(_CREATE):]
            queued = self._fail.get(name)
            if queued:
                raise queued.pop(0)
            if name not in self.server.extensions:
                await asyncio.sleep(0)  # not atomic: another session may insert the same name here
                if name in self.server.extensions:
                    self.server.violations += 1
                    raise asyncpg.exceptions.UniqueViolationError("duplicate key value violates unique constraint")
                self.server.extensions.add(name)
                self.server.created.append(name)
        return "OK"

    async def fetch(self, sql: str, *args: Any) -> list[Any]:
        self.log.append((sql, args))
        return []

    @asynccontextmanager
    async def transaction(self) -> AsyncIterator[None]:
        yield

    async def close(self) -> None:
        self.closed = True


class FakePool:
    """``acquire()`` yields a new FakeConnection on the shared FakeServer."""

    def __init__(self, server: FakeServer) -> None:
        self.server = server
        self.connections: list[FakeConnection] = []

    @asynccontextmanager
    async def acquire(self) -> AsyncIterator[FakeConnection]:
        conn = FakeConnection(self.server)
        self.connections.append(conn)
        yield conn
```
**Why**: the fake reproduces the two properties the fix depends on: advisory locks block, and `CREATE EXTENSION IF NOT
EXISTS` can lose a race. `fetch` returns no rows, so `_migrate` issues its `ALTER TABLE` statements as no-ops.

### `packages/ai-parrot/tests/knowledge/graphindex/test_pg_schema_extensions.py` (CREATE) — tests
```python
# APPEND below the FakePool class


def _statements(conn: FakeConnection) -> list[str]:
    return [sql for sql, _ in conn.log]


async def test_lock_wraps_every_create_extension() -> None:
    conn = FakeConnection(FakeServer())
    await pg_schema._ensure_extensions(conn)
    assert conn.log == [
        (_LOCK, (_KEY,)),
        (_CREATE + "vector", ()),
        (_CREATE + "btree_gist", ()),
        (_CREATE + "pg_trgm", ()),
        (_UNLOCK, (_KEY,)),
    ]


def test_lock_key_is_not_a_schema_name() -> None:
    with pytest.raises(ValueError):
        pg_schema.validate_schema_name(_KEY)


async def test_failure_raises_runtime_error_and_unlocks() -> None:
    denied = asyncpg.exceptions.InsufficientPrivilegeError("permission denied to create extension")
    conn = FakeConnection(FakeServer(), fail={"btree_gist": [denied]})
    with pytest.raises(RuntimeError, match="btree_gist") as info:
        await pg_schema._ensure_extensions(conn)
    assert info.value.__cause__ is denied
    assert _CREATE + "pg_trgm" not in _statements(conn)
    assert conn.log[-1] == (_UNLOCK, (_KEY,))


# FILL IN: test_unique_violation_retried_once — fail={"vector": [UniqueViolationError("dup")]}; no error raised;
#   _statements(conn).count(_CREATE + "vector") == 2; btree_gist and pg_trgm once each; conn.log[-1] is the unlock — AC3
# FILL IN: test_second_unique_violation_raises_runtime_error — two queued UniqueViolationError for "vector";
#   pytest.raises(RuntimeError, match="vector"); conn.log[-1] is the unlock — AC3
# FILL IN: test_concurrent_first_use_of_two_schemas_on_fresh_database — server = FakeServer(); asyncio.gather of
#   pg_schema.ensure_schema(FakePool(server), schema="graphindex_a") and the same with "graphindex_b";
#   sorted(server.created) == sorted(pg_schema._REQUIRED_EXTENSIONS) and server.violations == 0 — AC2
# FILL IN: test_ensure_schema_releases_extension_lock_before_schema_lock — pool = FakePool(FakeServer());
#   await pg_schema.ensure_schema(pool, schema="graphindex_t"); log = pool.connections[0].log;
#   log.index((_UNLOCK, (_KEY,))) < log.index((_LOCK, ("graphindex_t",))) — AC5
# FILL IN: test_create_pg_pool_bootstrap_takes_extension_lock(monkeypatch) — monkeypatch.setattr(asyncpg, "connect", ...)
#   with an async fake that records and returns a FakeConnection(FakeServer()), and asyncpg.create_pool with an async
#   fake (**kwargs) returning a sentinel object(); result = await pg_schema.create_pg_pool("postgresql://fake/db",
#   schema="graphindex_t"); result is the sentinel; the bootstrap connection's log is lock, the three CREATE, unlock;
#   it is closed — AC5
```
**Why**: the three complete tests fix the statement format the others reuse. On the base code,
`test_failure_raises_runtime_error_and_unlocks` and `test_concurrent_first_use_of_two_schemas_on_fresh_database` fail
with `NameError`, which is the regression they guard.

### FILL IN checklist
- [ ] `pg_schema.py::_ensure_extensions` — docstring from the spec skeleton; bounded by spec §3 Module 1
- [ ] `test_pg_schema_extensions.py` — the 5 FILL IN tests; bounded by AC2, AC3, AC5

---

## Acceptance Criteria

- [ ] Spec AC1–AC6 hold: the lock wraps every `CREATE EXTENSION` and is released on every path; two schemas' first uses
      on a fresh fake database both succeed with each extension created once and no unique violation; one retry on
      `UniqueViolationError`, a second raises `RuntimeError`; any `PostgresError` becomes `RuntimeError` naming the
      extension with the asyncpg error as `__cause__`, never `NameError`; the extension lock is released before the
      per-schema lock; `create_pg_pool`'s bootstrap connection takes and releases it; `pg_schema` imports no `asyncpg`.
- [ ] The 8 tests of spec §4 Unit Tests exist with those names and pass.
- [ ] `ruff check packages/ai-parrot/src/parrot/knowledge/graphindex/pg_schema.py packages/ai-parrot/tests/knowledge/graphindex/test_pg_schema_extensions.py` is clean.
- [ ] Regression (outside the Validation Contract): `pytest packages/ai-parrot/tests/knowledge/graphindex/test_pg_schema.py -q -k "tenant_schema_name or regconfig or sqlalchemy or default_dsn or validate_schema_name"`
      passes. The other tests of that file need a reachable Postgres.
- [ ] No public symbol, file or dependency beyond the spec's §3 skeleton, §6 Edit Sites and §7.

## Validation Commands

- `pytest packages/ai-parrot/tests/knowledge/graphindex/test_pg_schema_extensions.py -q`
- `pytest packages/ai-parrot/tests/knowledge/graphindex/test_pg_schema_import_clean.py -q`

---

## Test Specification

The tests are in the Implementation Blueprint: three complete and five FILL IN with their assertions. Run them with
`PYTHONPATH=packages/ai-parrot/src` from the worktree root and check that `pg_schema` resolves to the worktree (Key
Constraints).

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug graphindex-pg-schema-fixes --feature-id FEAT-1062`)
2. **Read the spec** at the path listed above for full context
3. **Check dependencies** — none for this task
4. **Verify the Codebase Contract** — before writing ANY code:
   - Confirm every import in "Verified Imports" still exists (`grep` or `read` the source)
   - Confirm every class/method in "Existing Signatures" still has the listed attributes
   - If anything has changed, update the contract FIRST, then implement
   - **NEVER** reference an import, attribute, or method not in the contract without verifying it exists
5. **Update status** in `sdd/tasks/index/graphindex-pg-schema-fixes.json` → `"in-progress"`
   (set `started_at`) and commit only that index file
6. **Implement** — start from the Implementation Blueprint blocks, complete every
   `# FILL IN:` marker, and never change a signature or path the blueprint fixes
7. **Verify** all acceptance criteria are met — run the Validation Commands
8. **Commit the code** — stage only the files this task lists (never `git add .` / `-A`)
9. **Close the task** with `parrot sdd task close TASK-6691 graphindex-pg-schema-fixes verified`
   — it moves this file to `sdd/tasks/completed/` and marks it `"done"` in the
   index; never move or copy the file by hand
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note


- Task: TASK-6691
- Feature: graphindex-pg-schema-fixes
- Implementation SHA: e73c7e5bf560408094dd8d84f08878e848b5d59d
- Closed at (UTC): 2026-12-20T01:48:09+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: ergo · Backend: nova · Model: us.amazon.ergo-1.0 · Attempts: 1 · Duration: 140.99s · Tokens: 901414 in / 11582 out |
