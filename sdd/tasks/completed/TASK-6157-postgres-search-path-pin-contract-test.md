# TASK-6157: Real PostgreSQL contract test for the search_path pin

**Feature**: FEAT-978 — Schema graph — FEAT-938 review gaps: SQL subset, column rights, legacy origin, demo and search_path proof
**Spec**: `sdd/specs/schema-graph-runtime-fixes.spec.md`
**Status**: done
**Priority**: low
**Estimated effort**: S (< 2h)
**Depends-on**: none
**Assigned-to**: unassigned

**Discovered-from**: `issue:da8bcf2c5f6c`

---

## Context

`PgGraphAdapter` pins `search_path` to `pg_catalog` during scans and executions (`graph_adapters.py:299`, `:617`) so
that `format_type()` and `pg_get_expr()` render schema-qualified text and structural hashes match between scan and
execution. The only test checks the SQL sent to a fake (`test_graph_adapters.py:621`). The existing contract
fixture creates its own schema, which is not on the default `search_path`, so it cannot observe the pin
(`issue:da8bcf2c5f6c` item 6). Implements spec §3 Module 5, rule **R-P1**. Test-only task.

---

## Scope

**Ladder**: R1 · reuses the `disposable` fixture pattern and the scratch-database pattern · est. ~70 LOC

- Add the `public_scratch` fixture and `test_postgres_search_path_pin_qualifies_public_types_and_defaults` to
  `test_graph_connector_contracts.py` (appended at end of file).

**NOT in scope**: any source change; CI provisioning of a `CREATEDB`-capable DSN (the test skips without one).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/tests/integration/knowledge/wiki/test_graph_connector_contracts.py` | MODIFY | one fixture + one test appended at end of file |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
# Already imported in test_graph_connector_contracts.py (:5-22):
import os, uuid
from typing import Any, AsyncIterator
from urllib.parse import urlsplit, urlunsplit
import asyncpg, pytest, pytest_asyncio
from parrot.knowledge.wiki.schema.graph_adapters import BigQueryGraphAdapter, PgGraphAdapter
from parrot.knowledge.wiki.schema.graph_models import ConnectionSpec, GraphError, GraphLimits, GraphSnapshot, QueryRequest
```

### Existing Signatures to Use
```python
# test_graph_connector_contracts.py (321 lines)
def _limits() -> GraphLimits                                             # :25
def _snapshot(connection: ConnectionSpec, tables: tuple = (), relations: tuple = ()) -> GraphSnapshot  # :44
@pytest_asyncio.fixture
async def disposable(monkeypatch) -> AsyncIterator[tuple[Any, str, ConnectionSpec]]   # :61 — env handling :63-67
async def test_postgres_real_catalog_and_readonly_execution(disposable)  # :111 — scan/execute/close pattern

# graph_adapters.py
class PgGraphAdapter:
    def __init__(self, connection: ConnectionSpec, limits: GraphLimits)
    async def scan(self) -> CatalogScan        # .tables (TableNode with .ref.table, .columns: ColumnFact(ref.path, data_type, default)), .relations
    async def execute(self, request: QueryRequest, snapshot: GraphSnapshot) -> ExecutionResult
    async def close(self) -> None
    async def _assert_database(self, raw)      # :399 — current_database() must equal connection.database

# tests/storage/backends/test_postgres_durable_contract.py — scratch database pattern
def _dsn_for(dbname: str) -> str: return urlunsplit(urlsplit(DSN)._replace(path=f"/{dbname}"))   # :37
# CREATE DATABASE "<name>" (:49), DROP DATABASE IF EXISTS "<name>" WITH (FORCE) (:53)
```

### Does NOT Exist
- ~~`public_scratch`~~ — new in this task.
- ~~A default PostgreSQL DSN in the dev environment~~ — none of `GRAPH_DATABASE_TEST_PG_DSN`, `POSTGRES_TEST_DSN`
  is set on the dev host; the test must skip cleanly (exit 0, reported as skipped).

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/tests/integration/knowledge/wiki/test_graph_connector_contracts.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_adapters.py#PgGraphAdapter.scan"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- Skip when `GRAPH_DATABASE_TEST_PG_DSN` is unset; `pytest.fail` instead when `GRAPH_DATABASE_REQUIRE_PG` is set
  (same rule as `disposable`). Skip (or fail under `REQUIRE`) when `CREATE DATABASE` is refused.
- Always drop the scratch database `WITH (FORCE)` and close every connection, even when the test fails.
- The control assertion is what proves the test can detect a missing pin; keep it.

---

## Implementation Blueprint

### `test_graph_connector_contracts.py` (MODIFY — append at end of file)
```python
@pytest_asyncio.fixture
async def public_scratch(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[tuple[Any, ConnectionSpec]]:
    """Create a scratch database whose user type and serial live in public, on the default search_path."""
    dsn = os.environ.get("GRAPH_DATABASE_TEST_PG_DSN")
    required = bool(os.environ.get("GRAPH_DATABASE_REQUIRE_PG"))
    if not dsn:
        if required:
            pytest.fail("GRAPH_DATABASE_REQUIRE_PG is set but GRAPH_DATABASE_TEST_PG_DSN is missing.")
        pytest.skip("GRAPH_DATABASE_TEST_PG_DSN is required for the public-schema PostgreSQL contract target")
    name = f"graph_sp_{uuid.uuid4().hex[:12]}"
    admin = await asyncpg.connect(dsn)
    try:
        await admin.execute(f'CREATE DATABASE "{name}"')
    except asyncpg.InsufficientPrivilegeError:
        await admin.close()
        if required:
            pytest.fail("GRAPH_DATABASE_REQUIRE_PG is set but the DSN cannot create a scratch database.")
        pytest.skip("The PostgreSQL contract DSN cannot create a scratch database")
    scratch_dsn = urlunsplit(urlsplit(dsn)._replace(path=f"/{name}"))
    scratch = None
    try:
        scratch = await asyncpg.connect(scratch_dsn)
        await scratch.execute("CREATE TYPE public.mood AS ENUM ('ok', 'bad')")
        await scratch.execute(
            "CREATE TABLE public.items (id serial PRIMARY KEY, mood public.mood NOT NULL DEFAULT 'ok')"
        )
        monkeypatch.setenv("GRAPH_TEST_QUERY_DSN", scratch_dsn)
        connection = ConnectionSpec(
            connection_id="graph-test-pg-public",
            driver="pg",
            database=name,
            schemas=("public",),
            credentials_env="GRAPH_TEST_QUERY_DSN",
            generation=1,
        )
        yield scratch, connection
    finally:
        if scratch is not None:
            await scratch.close()
        await admin.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')
        await admin.close()


_CATALOG_TEXT = (
    "SELECT format_type(a.atttypid, a.atttypmod), pg_get_expr(d.adbin, d.adrelid) "
    "FROM pg_attribute a LEFT JOIN pg_attrdef d ON d.adrelid = a.attrelid AND d.adnum = a.attnum "
    "WHERE a.attrelid = 'public.items'::regclass AND a.attname = $1"
)


@pytest.mark.asyncio
async def test_postgres_search_path_pin_qualifies_public_types_and_defaults(
    public_scratch: tuple[Any, ConnectionSpec],
) -> None:
    """Scans render public types and sequences schema-qualified, and execution after the scan sees no drift."""
    scratch, connection = public_scratch
    # Control: the default search_path renders both unqualified, so a missing pin would be visible.
    mood_type, _mood_default = await scratch.fetchrow(_CATALOG_TEXT, "mood")
    _id_type, id_default = await scratch.fetchrow(_CATALOG_TEXT, "id")
    assert mood_type == "mood" and "public." not in id_default

    adapter = PgGraphAdapter(connection, _limits())
    try:
        scan = await adapter.scan()
        # FILL IN: items = the table with ref.table == "items"; columns by ref.path[0];
        #          assert columns["mood"].data_type == "public.mood";
        #          assert "public.items_id_seq" in (columns["id"].default or "");
        #          result = await adapter.execute(QueryRequest(connection_id=connection.connection_id,
        #              sql="SELECT id FROM public.items", revision=1, generation=1),
        #              _snapshot(connection, scan.tables, scan.relations));
        #          assert result.columns == ("id",)  (no GraphError("schema_changed")) — bounded by AC9
    finally:
        await adapter.close()
```

### FILL IN checklist
- [ ] scan and execution assertions — bounded by AC9.

---

## Acceptance Criteria

- [ ] Without `GRAPH_DATABASE_TEST_PG_DSN` the test is skipped (not errored) (spec AC9).
- [ ] With a `CREATEDB`-capable DSN: the control shows unqualified text, the scan shows `public.mood` and
      `public.items_id_seq`, and execution after the scan succeeds (AC9).
- [ ] The scratch database is always dropped.
- [ ] `ruff check` clean on the file.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/integration/knowledge/wiki/test_graph_connector_contracts.py -q -rs`
  (expect the new test to be reported as skipped on a host without the DSN)

---

## Test Specification

```python
# test_graph_connector_contracts.py
# - public_scratch (new fixture)
# - test_postgres_search_path_pin_qualifies_public_types_and_defaults (new)
```

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug schema-graph-runtime-fixes --feature-id FEAT-978`)
2. **Read the spec** at the path listed above for full context
3. **Check dependencies** — every `Depends-on` task must be `"done"` in the
   per-spec index `sdd/tasks/index/schema-graph-runtime-fixes.json`
4. **Verify the Codebase Contract** before writing any code; update it first if anything moved
5. **Update status** in the per-spec index → `"in-progress"` (set `started_at`) and commit only that file
6. **Implement** from the Implementation Blueprint, completing every `# FILL IN:` marker
7. **Verify** all acceptance criteria — run the Validation Commands with `PYTHONPATH` set to every `packages/*/src` of the worktree
8. **Commit the code** — stage only the files this task lists
9. **Close the task** with `parrot sdd task close TASK-6157 schema-graph-runtime-fixes verified`
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note


- Task: TASK-6157
- Feature: schema-graph-runtime-fixes
- Implementation SHA: 52261cb533faded44c68b67339c5d6f9fa86cb21
- Closed at (UTC): 2026-12-05T21:41:05+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 1 · Duration: ~165s · Tokens: 115645 total |
