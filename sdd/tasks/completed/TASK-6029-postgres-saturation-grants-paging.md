# TASK-6029: PostgreSQL adapter saturation, grant denial and bounded paging

**Feature**: FEAT-961 — Graph database follow-ups — targeted refresh keys, no sampling, comment-aware hash, PostgreSQL limits
**Spec**: `sdd/specs/schema-graph-service-tech-debt.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6028
**Assigned-to**: unassigned
**Discovered-from**: `issue:b36599b43fb0`

---

## Context

Spec §2 M5 / §3 Module 4. Ledger `issue:b36599b43fb0` (tech_debt, major): the PostgreSQL adapter's real-server paths
lack contract cases for lock interleaving, role grant denial and byte-cap truncation; a fetch page is buffered before
the byte cap; and a saturated adapter waits on its session lock until `execution_timeout` instead of rejecting with
`capacity_exceeded`. The CI step that sets `GRAPH_DATABASE_TEST_PG_DSN` already exists (`.github/workflows/ci.yml:404`).
A single oversized row and live BigQuery stay out of scope (spec Non-Goals; follow-up ledger issue).

---

## Scope

- `PgGraphAdapter._execute_session`: reject with `GraphError("capacity_exceeded", "The connection has no free
  execution capacity.")` when `self._lock.locked()`, before acquiring it.
- `PgGraphAdapter.execute`: map `pg_errors.InsufficientPrivilegeError` to `GraphError("access_denied", "The database
  role cannot read a referenced object.")`, before the generic `except Exception`.
- `PgGraphAdapter._read_pg_rows`: page explicitly through `cursor = await statement.cursor(*values)` and
  `await cursor.fetch(page)`; first page 1 row, then
  `max(1, min(rows_left + 1, _CURSOR_PREFETCH, budget_left // largest_row + 1))`.
- Unit tests with the doubles; real-PostgreSQL contract cases for lock interleaving + saturation, grant denial and
  byte-cap truncation.

**NOT in scope**: BigQuery execution, `GraphQueryRuntime`, CI, oversized single rows.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_adapters.py` | MODIFY | Saturation, privilege mapping, paging |
| `packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_adapters.py` | MODIFY | Awaitable cursor double; unit tests |
| `packages/ai-parrot/tests/integration/knowledge/wiki/test_graph_connector_contracts.py` | MODIFY | Real-PostgreSQL cases |

---

## Codebase Contract (Anti-Hallucination)

> **CRITICAL**: verified at `09b26ad738` (origin/dev). TASK-6026/6028 change other lines of `graph_adapters.py` first.

### Verified Imports
```python
from asyncpg import exceptions as pg_errors  # graph_adapters.py:21 — pg_errors.InsufficientPrivilegeError exists in asyncpg
import asyncpg  # test_graph_connector_contracts.py:10
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_adapters.py
_CURSOR_PREFETCH = 10  # line 50
def _json_size(value: Any) -> int:  # line 113
class PgGraphAdapter:
    self._lock = asyncio.Lock()  # line 282 (one unpooled session; scan, close and _execute_session take it)
    async def execute(self, request: QueryRequest, expected: GraphSnapshot) -> ExecutionResult:  # line 308
        # lines 320-328:
        #     except GraphError: raise
        #     except (asyncio.TimeoutError, pg_errors.QueryCanceledError, pg_errors.LockNotAvailableError): -> execution_timeout
        #     except (pg_errors.UndefinedTableError, pg_errors.UndefinedColumnError): -> schema_changed
        #     except Exception as exc: -> query_failed
    async def _execute_session(self, sql, values, tables):  # line 600; `async with self._lock:` at line 604
        # sets statement_timeout and lock_timeout to timeout_seconds, then LOCK TABLE ... IN ACCESS SHARE MODE per table
    async def _read_pg_rows(self, raw, sql, values) -> tuple[tuple[str, ...], tuple[tuple[Any, ...], ...], bool]:  # line 626
        # lines 630-642: prefetch = min(self.limits.max_rows + 1, _CURSOR_PREFETCH)
        #                async for record in statement.cursor(*values, prefetch=prefetch): ...
# asyncpg: `await prepared_statement.cursor(*args)` returns a Cursor (inside a transaction); `await cursor.fetch(n)` -> list[Record]

# packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_adapters.py
class _Statement:  # line 105 — cursor() is an async generator yielding {"number": 1..3}; records ("cursor", args)
async def test_pg_same_session_and_bounds(monkeypatch):  # line 361 — asserts ("cursor", (9,)) in raw.calls and
                                                         # rows ((1,), (2,)) truncated (max_rows=2); keep both true
async def _code(awaitable) -> str  # line 316

# packages/ai-parrot/tests/integration/knowledge/wiki/test_graph_connector_contracts.py
def _limits() -> GraphLimits  # line 24 — max_rows=2, max_result_bytes=1024, timeout_seconds=5, max_concurrency=1
def _snapshot(connection, tables=(), relations=()) -> GraphSnapshot  # line 43
async def disposable(monkeypatch)  # line 60 — yields (admin, schema, connection); schema has parent(id), child, view report;
                                   # creates a LOGIN role with SELECT on all tables when permitted and points
                                   # GRAPH_TEST_QUERY_DSN at it; otherwise the query DSN is the admin DSN
async def test_postgres_drift_interleavings(disposable):  # line 138
```

### Does NOT Exist
- ~~a role name exposed by the `disposable` fixture~~ — read it with `SELECT current_user` over
  `os.environ["GRAPH_TEST_QUERY_DSN"]`; skip the grant test when it equals the admin's `current_user`.
- ~~`GraphLimits.max_page_rows`~~ — the page bound uses `_CURSOR_PREFETCH`, `max_rows` and `max_result_bytes`.
- ~~an existing `except pg_errors.InsufficientPrivilegeError`~~ in `graph_adapters.py`.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_adapters.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_adapters.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/integration/knowledge/wiki/test_graph_connector_contracts.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_adapters.py#PgGraphAdapter.execute",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_adapters.py#PgGraphAdapter._execute_session",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_adapters.py#PgGraphAdapter._read_pg_rows",
    "sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_adapters.py#_Statement",
    "sym:packages/ai-parrot/tests/integration/knowledge/wiki/test_graph_connector_contracts.py#disposable"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- In asyncio, `if self._lock.locked(): raise ...` followed by `async with self._lock:` cannot interleave: an
  uncontended `acquire()` returns without yielding.
- The `truncated` flag keeps its meaning: `True` only when a row was withheld by the row or byte cap.
- Contract tests must leave nothing behind: the fixture drops the schema and role; roll back any admin transaction
  in `finally`.

---

## Implementation Blueprint

### Steps (in order)
1. Add the saturation guard and the privilege mapping — *why*: fail fast with stable codes.
2. Rewrite `_read_pg_rows` — *why*: bound buffered rows by the remaining budget.
3. Make the `_Statement` double return an awaitable cursor with `fetch(n)`, add unit tests — *why*: the old double
   only supports `async for`.
4. Add the three contract cases; run them against a disposable database.

### `graph_adapters.py` (MODIFY — `_execute_session`)
```python
# occurrences: 3 (verified: grep -c 'async with self._lock:' graph_adapters.py)
# FILL IN: disambiguate — use the one directly under
#   `"""Lock, verify, read and verify again inside one READ COMMITTED READ ONLY session."""` (line 603); insert above it:
        if self._lock.locked():
            # One unpooled session per adapter: waiting would only turn saturation into a timeout.
            raise GraphError("capacity_exceeded", "The connection has no free execution capacity.")
```

### `graph_adapters.py` (MODIFY — `execute`)
```python
# occurrences: 1 (verified: grep -c 'except (pg_errors.UndefinedTableError, pg_errors.UndefinedColumnError):' graph_adapters.py)
# AFTER the two lines of that except block (lines 324-325), insert:
        except pg_errors.InsufficientPrivilegeError:
            raise GraphError("access_denied", "The database role cannot read a referenced object.") from None
```

### `graph_adapters.py` (MODIFY — `_read_pg_rows`)
```python
# occurrences: 1 (verified: grep -c 'async for record in statement.cursor(*values, prefetch=prefetch):' graph_adapters.py)
# REPLACE the body after `columns = ...` (lines 631-642) with:
        rows: list[tuple[Any, ...]] = []
        released = 0
        largest = 0
        cursor = await statement.cursor(*values)
        while True:
            # FILL IN: page = 1 before the first row, else the spec §2 M5 bound
            records = await cursor.fetch(page)
            for record in records:
                row = tuple(record.values())
                size = _json_size(row)
                if len(rows) >= self.limits.max_rows or released + size > self.limits.max_result_bytes:
                    return columns, tuple(rows), True
                rows.append(row)
                released += size
                largest = max(largest, size)
            if len(records) < page:
                return columns, tuple(rows), False
# Docstring: "Page a prepared statement through a cursor; pages never outgrow the remaining row and byte budget."
```

### `test_graph_adapters.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'class _Statement:' test_graph_adapters.py)
# Replace the async-generator cursor with an awaitable that returns a page-recording cursor:
class _Cursor:
    """Asyncpg-shaped cursor double that records each requested page size."""

    def __init__(self, connection: "_PgConnection", records: list[dict[str, Any]]) -> None:
        self.connection = connection
        self.records = records

    async def fetch(self, count: int) -> list[dict[str, Any]]:
        self.connection.pages.append(count)
        page, self.records = self.records[:count], self.records[count:]
        return page

# _Statement.cursor(self, *args, **kwargs) stays a plain method: record ("cursor", args), apply drift_on_read,
#   and return a coroutine resolving to _Cursor(self.connection, [{"number": n} for n in self.connection.numbers]).
# _PgConnection.__init__: add `self.pages: list[int] = []` and `self.numbers: list[int] = [1, 2, 3]`.
# FILL IN: test_pg_busy_session_rejects_and_grant_denial_maps — with adapter._lock held, execute -> "capacity_exceeded"
#          and no ("prepare", ...) call; a _PgConnection subclass whose execute raises
#          pg_errors.InsufficientPrivilegeError("permission denied") on "LOCK TABLE" -> "access_denied"
# FILL IN: test_pg_pages_follow_the_byte_budget — first page 1, every page <= the bound, caps still truncate
```

### `test_graph_connector_contracts.py` (MODIFY)
```python
# AFTER — append below test_postgres_drift_interleavings (ends at line 157)
# FILL IN: test_postgres_lock_wait_and_saturation — admin `tr = admin.transaction(); await tr.start()`,
#   `LOCK TABLE {schema}.parent IN ACCESS EXCLUSIVE MODE`; adapter with timeout_seconds=1: a first execute ends in
#   "execution_timeout"; a second execute started while the first waits ends in "capacity_exceeded"; after
#   `await tr.rollback()` the query succeeds. Roll back in `finally`.
# FILL IN: test_postgres_revoked_grant_maps_to_access_denied — query role from GRAPH_TEST_QUERY_DSN; skip when it is
#   the admin role; scan, `REVOKE SELECT ON {schema}.parent FROM <role>`, execute -> "access_denied"
# FILL IN: test_postgres_byte_cap_truncates — admin creates {schema}.blob(id int primary key, payload text), inserts
#   three 600-character rows, grants SELECT to the query role when it differs; scan; execute
#   `SELECT id, payload FROM {schema}.blob ORDER BY id` -> one row, truncated is True
```

### FILL IN checklist
- [ ] page-size expression
- [ ] cursor double + the two unit tests
- [ ] the three contract tests, each cleaning up after itself

---

## Acceptance Criteria

- [ ] AC5: a busy adapter rejects with `capacity_exceeded`; a privilege error maps to `access_denied`; paging follows
  the spec bound.
- [ ] Unit validation commands pass with `PYTHONPATH=packages/ai-parrot/src`; the contract file passes against a
  disposable PostgreSQL (`GRAPH_DATABASE_TEST_PG_DSN`, never committed) and skips without it.
- [ ] `ruff check` reports nothing on the three files.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_adapters.py -q`
- `pytest packages/ai-parrot/tests/integration/knowledge/wiki/test_graph_connector_contracts.py -q`

---

## Test Specification

See the blueprint. `test_pg_same_session_and_bounds` must keep asserting `("cursor", (9,)) in raw.calls` and rows
`((1,), (2,))` truncated.

---

## Agent Instructions

1. Work in the feature worktree; TASK-6028 must be `done`.
2. Verify the Codebase Contract; mark the task `in-progress`.
3. Implement; run the validation commands (the contract file with a disposable DSN); commit only the three files.
4. Close with `scripts/sdd/close_task.sh TASK-6029 schema-graph-service-tech-debt verified`, fill in the Completion
   Note, commit the SDD state.

---

## Completion Note

**Completed**: 2026-12-04 · implementation commit `1079139d0f` · verification: verified

- `_execute_session` rejects with `capacity_exceeded` when the adapter's session lock is held; `execute` maps
  `InsufficientPrivilegeError` to `access_denied` (before the generic `query_failed`).
- `_read_pg_rows` pages through `await statement.cursor(*values)` + `cursor.fetch(page)`: first page 1 row, then
  `max(1, min(rows_left + 1, _CURSOR_PREFETCH, budget_left // largest + 1))`. `truncated` is still True only when a
  row is withheld (an exact `max_rows` result reports False).
- Unit: `_Statement.cursor` now returns an awaitable `_Cursor` that records page sizes; new
  `test_pg_busy_session_rejects_and_grant_denial_maps` and `test_pg_pages_follow_the_byte_budget`;
  `test_pg_same_session_and_bounds` unchanged and passing. Blueprint deviation: the byte-budget test expects pages
  `[1, 8]` — the `+1` probe row inside the second page proves truncation, so no third fetch happens.
- Contract (real PostgreSQL): `test_postgres_lock_wait_and_saturation`, `test_postgres_revoked_grant_maps_to_access_denied`,
  `test_postgres_byte_cap_truncates`. Run against a throwaway database on the local container: 6 passed, no skips;
  without `GRAPH_DATABASE_TEST_PG_DSN`: 1 passed, 5 skipped. Against an origin/dev baseline tree the saturation and
  grant cases fail (`execution_timeout`, `query_failed`), so they pin the fix; the byte-cap case passes on both
  (coverage the issue asked for, not a behavior change).
- Graph unit suite: 113 passed (`PYTHONPATH=packages/ai-parrot/src`); ruff and black clean on the 3 files.
- Also restores a literal em dash in the per-spec index that the TASK-6029 start commit had re-encoded as `\u2014`.
