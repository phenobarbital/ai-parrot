# TASK-6434: One Postgres schema per tenant, opt-in, over a shared pool

**Feature**: FEAT-1022 — GraphIndex: source-dated versions, queryable attributes, working vectors and entity crossing
**Spec**: `sdd/specs/graphindex-attributes-temporal-crossing.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6433
**Assigned-to**: unassigned

---

## Context

Two tenants that share a schema read and **overwrite** each other's nodes (spec §1, probes D and K). A deployment can now
open each tenant in its own schema, and an instance bound to a tenant refuses any other. The shared schema keeps working as
it does today. Implements the persistence part of spec §3 Module 3 (goal G6).

---

## Scope

**Ladder**: R6 · reuses `PostgresPersistence(pool=, schema=)` (`knowledge/graphindex/persist_postgres.py:226`) · part of the 75 LOC of Module 3

- `PostgresPersistence`: optional `tenant_id`; `_ensure_pool(ctx)` refuses a missing or different context when bound.
- Pass `ctx` in the 14 calls of `_ensure_pool()` inside the class.
- `_create_postgres`: `tenant_id` option. `build_graph_memory_toolkit`: `isolate_tenant` and `pool`.
- Tests with two tenants over one pool. Text, vector and crossing are added to the same test by TASK-6438.

**NOT in scope**: copying data between schemas; switching any existing deployment; `PostgresWikiStore`, which has its own `_ensure_pool`.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/graphindex/persist_postgres.py` | MODIFY | `tenant_id` in the constructor, guard in `_ensure_pool(ctx)` |
| `packages/ai-parrot/src/parrot/knowledge/graphindex/backends.py` | MODIFY | `tenant_id` option of the Postgres backend |
| `packages/ai-parrot/src/parrot/knowledge/graphindex/factory.py` | MODIFY | `isolate_tenant` and `pool` |
| `packages/ai-parrot/tests/knowledge/graphindex/test_tenant_isolation.py` | CREATE | unit and live tests |

---

## Codebase Contract (Anti-Hallucination)

> **CRITICAL**: verified against `dev` @ `4bf2afef54`. Use these imports, names and signatures verbatim. Anything not
> listed here must be checked with `grep` or `read` before use. Lines in files that an earlier task of this feature also
> edits may have moved: search the quoted text, not the number.

### Verified Imports
```python
from parrot.knowledge.graphindex.pg_schema import create_pg_pool, resolve_pg_settings, tenant_schema_name   # last one from TASK-6433
from parrot.knowledge.graphindex.backends import create_graph_persistence
from parrot.knowledge.graphindex.factory import build_graph_memory_toolkit, make_stub_tenant_context
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/knowledge/graphindex/persist_postgres.py
class PostgresPersistence:                                                                       # :207
    def __init__(self, dsn=None, *, pool=None, schema: str = "graphindex") -> None: ...            # :226
    async def _ensure_pool(self) -> asyncpg.Pool: ...                                              # :240
    async def close(self) -> None: ...                                                            # :256 — closes only its own pool

# packages/ai-parrot/src/parrot/knowledge/graphindex/backends.py
async def _create_postgres(*, dsn=None, schema=None, pool=None, **_) -> GraphPersistence: ...      # :199

# packages/ai-parrot/src/parrot/knowledge/graphindex/factory.py
def _backend_options(backend, *, db_dir, dsn, schema, backend_explicit) -> dict[str, Any]: ...     # :197
async def build_graph_memory_toolkit(db_dir=None, tenant_id="default", agent_id="agent", run_id=None, embedder=None,
    client=None, dimension=DEFAULT_DIMENSION, backend=None, dsn=None, schema="graphindex") -> "GraphIndexToolkit": ...  # :232
```

### Does NOT Exist
- ~~a tenant column in any table~~ — rejected in the spec; isolation is the schema.
- ~~`TenantContext.pgvector_schema` as a schema of GraphIndex~~ — ignored on purpose.
- ~~`GraphBackendSpec.capabilities` entries for tenants or crossing~~ — add none.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/knowledge/graphindex/persist_postgres.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/knowledge/graphindex/backends.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/knowledge/graphindex/factory.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/knowledge/graphindex/test_tenant_isolation.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/knowledge/graphindex/persist_postgres.py#PostgresPersistence",
    "sym:packages/ai-parrot/src/parrot/knowledge/graphindex/persist_postgres.py#PostgresPersistence._ensure_pool",
    "sym:packages/ai-parrot/src/parrot/knowledge/graphindex/backends.py#_create_postgres",
    "sym:packages/ai-parrot/src/parrot/knowledge/graphindex/factory.py#build_graph_memory_toolkit",
    "sym:packages/ai-parrot/src/parrot/knowledge/graphindex/factory.py#_backend_options"
  ]
}
```

---

## Implementation Notes

- The guard is in `_ensure_pool` because every public method goes through it: a method added later cannot forget it.
- Every SQL statement already names the schema (`{self._schema}.`), so the `search_path` of a shared pool does not matter.
- A pool given by the caller must have the pgvector codec registered (`create_pg_pool` does it); say so in the docstrings.
- Postgres tests: see `GRAPHINDEX_PG_DSN` in TASK-6433. Read only that variable, and skip without it.

---

## Implementation Blueprint

> **CRITICAL — Executor-ready starting point.** Write each block to its declared path nearly verbatim, then complete
> every `# FILL IN:` marker. Never change a signature, class name or file path the blueprint fixes.

### Steps (in order)
1. Edit the persistence — *why*: the registry and the factory only choose arguments.
2. Edit `_create_postgres`, then the factory.
3. Write the tests.

### `packages/ai-parrot/src/parrot/knowledge/graphindex/persist_postgres.py` (MODIFY)
```python
# occurrences: 1 — REPLACE the signature of __init__ (:226-:232) and add one attribute
    def __init__(
        self,
        dsn: Optional[str] = None,
        *,
        pool: Optional[asyncpg.Pool] = None,
        schema: str = "graphindex",
        tenant_id: Optional[str] = None,
    ) -> None:
        self._tenant_id = tenant_id
        # ... the existing assignments stay

# occurrences: 1 — REPLACE `    async def _ensure_pool(self) -> asyncpg.Pool:` (:240) and its docstring
    async def _ensure_pool(self, ctx: Optional[TenantContext] = None) -> asyncpg.Pool:
        """Lazily create (or reuse) the connection pool and ensure the schema.

        Args:
            ctx: Context of the call. Required when the instance is bound to a tenant.

        Returns:
            A ready-to-use asyncpg pool with the ``graphindex.*`` schema already migrated.

        Raises:
            PermissionError: When the instance is bound to a tenant and ``ctx`` is missing or names another one.
        """
        if self._tenant_id is not None and getattr(ctx, "tenant_id", None) != self._tenant_id:
            raise PermissionError(
                f"PostgresPersistence is bound to tenant {self._tenant_id!r}; "
                f"refused a call for {getattr(ctx, 'tenant_id', None)!r}"
            )
        # ... the existing body stays

# occurrences: 14 (verified: grep -c '        pool = await self._ensure_pool()' persist_postgres.py)
# REPLACE all of them with:
        pool = await self._ensure_pool(ctx)
```
**Why**: the check runs before any connection is opened, so a wrong call has no effect. Every one of the 14 methods has a
`ctx` parameter.

### `packages/ai-parrot/src/parrot/knowledge/graphindex/backends.py` (MODIFY)
```python
# occurrences: 1 — `async def _create_postgres(` (:199): add `tenant_id: str | None = None,` after `pool`, and start the body:
    if tenant_id is not None:
        if schema is not None:
            raise ValueError("graph backend 'postgres': pass schema or tenant_id, not both")
        schema = tenant_schema_name(tenant_id)
# then pass `tenant_id=tenant_id` in both `PostgresPersistence(...)` calls, and import `tenant_schema_name` next to
# `resolve_pg_settings` (the import is inside the function).
```
**Why**: `resolve_pg_settings(schema=schema)` gives an explicit schema priority over `GRAPHINDEX_PG_SCHEMA`, so the
environment cannot move a tenant to the shared schema.

### `packages/ai-parrot/src/parrot/knowledge/graphindex/factory.py` (MODIFY)
```python
# occurrences: 1 — in _backend_options, REPLACE `        return {"dsn": dsn, "schema": schema}` (:228)
        options: dict[str, Any] = {"dsn": dsn, "pool": pool}
        options.update({"tenant_id": tenant_id} if isolate_tenant else {"schema": schema})
        return options
# and BEFORE `    if backend == "sqlite":` insert:
    if backend != "postgres" and (isolate_tenant or pool is not None):
        raise ValueError(f"build_graph_memory_toolkit: isolate_tenant and pool need backend='postgres', not {backend!r}")
    if isolate_tenant and schema != "graphindex":
        raise ValueError("build_graph_memory_toolkit: pass schema or isolate_tenant, not both")
# _backend_options gains the keyword arguments `tenant_id: str, isolate_tenant: bool, pool: Optional[Any]`.

# occurrences: 1 — in build_graph_memory_toolkit, AFTER `    schema: str = "graphindex",` (:242) insert:
    isolate_tenant: bool = False,
    pool: Optional[Any] = None,
```
**Why**: both options are keyword-like additions at the end, so no caller changes. A pool given by the caller is never
closed here: `close()` only closes a pool that the instance created.

### FILL IN checklist
- [ ] Docstrings of the class, `_create_postgres`, `_backend_options` and `build_graph_memory_toolkit` — correct the two
      sentences that say Postgres is never partitioned by tenant
- [ ] test bodies below

---

## Acceptance Criteria

- [ ] Two tenants in their own schemas, over one pool, keep the same node id apart; closing one leaves the pool open
- [ ] A bound instance raises `PermissionError` for another tenant and for a missing context, on every public method
- [ ] Without the new options the schema, the data and the behaviour are the ones of today
- [ ] `schema` with `tenant_id`, and `isolate_tenant` on another backend, raise `ValueError`
- [ ] `ruff check` is clean on the files of this task, and no file outside the table above changes
- [ ] No public symbol, file or dependency beyond the ones this task declares

---

## Validation Commands

- `pytest packages/ai-parrot/tests/knowledge/graphindex/test_tenant_isolation.py -q`
- `pytest packages/ai-parrot/tests/knowledge/graphindex/test_persistence_dispatch.py -q`
- `pytest packages/ai-parrot/tests/knowledge/graphindex/test_persist_postgres.py -q`

---

## Test Specification

```python
# packages/ai-parrot/tests/knowledge/graphindex/test_tenant_isolation.py — live tests marked with skipif(not os.environ.get("GRAPHINDEX_PG_DSN"))
def test_schema_name_is_safe_and_distinct(): ...
async def test_options_are_exclusive(): ...                    # ValueError cases, no database
async def test_isolation_needs_postgres(tmp_path): ...         # sqlite + isolate_tenant=True raises
async def test_two_tenants_one_pool(shared_pool): ...          # same node id "person:steven", different titles; load_graph
async def test_bound_instance_refuses_other_tenant(shared_pool): ...   # load_graph, persist_graph, list_commits, is_stale
async def test_concurrent_first_use(shared_pool): ...          # 8 persistences of one new tenant, asyncio.gather
async def test_default_schema_is_unchanged(): ...              # create_graph_persistence("postgres", dsn=...)._schema
```
`shared_pool` is a fixture: `create_pg_pool(DSN, schema="public")`, and it drops the schemas it created at the end.

---

## Agent Instructions

1. **Work in the feature worktree** — never on `dev`
   (`parrot sdd worktree ensure --slug graphindex-attributes-temporal-crossing --feature-id FEAT-1022`)
2. **Read the spec** at the path listed above for full context
3. **Check dependencies** — every `Depends-on` task must be `"done"` in `sdd/tasks/index/graphindex-attributes-temporal-crossing.json`
4. **Verify the Codebase Contract** before writing code; if something changed, update the contract first
5. **Update status** in the per-spec index → `"in-progress"` (set `started_at`) and commit only that file
6. **Implement** — start from the blueprint blocks, complete every `# FILL IN:` marker
7. **Verify** the acceptance criteria — run the Validation Commands with
   `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-tools/src` inside the worktree
8. **Commit the code** — stage only the files this task lists (never `git add .` / `-A`)
9. **Close the task** with `parrot sdd task close TASK-6434 graphindex-attributes-temporal-crossing verified`; never move the file by hand
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note


- Task: TASK-6434
- Feature: graphindex-attributes-temporal-crossing
- Implementation SHA: 6c77e36aa164b0d33b662fb4dbfdd633481dbdb3
- Closed at (UTC): 2026-12-14T21:53:01+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: 454.91s · Tokens: n/a |
