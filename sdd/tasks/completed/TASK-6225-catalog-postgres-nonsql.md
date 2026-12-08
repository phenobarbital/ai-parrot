# TASK-6225: Postgres CRUD gate and deferred non-SQL denial

**Feature**: FEAT-988 — Data Catalog

**Spec**: `sdd/specs/data-catalog.spec.md`

**Status**: done

**Priority**: high

**Estimated effort**: M (2–4h)

**Depends-on**: TASK-6224

**Assigned-to**: unassigned


## Context


Implement spec module(s) M6 for the default-deny data catalog. The approved spec is authoritative; this task supplies bounded implementation and verification instructions.


## Scope


**Ladder**: R7 · reuses `SQLToolkit._check_query_safety` — verified: `packages/ai-parrot/src/parrot/bots/database/toolkits/sql.py:578`; `PostgresToolkit._resolve_table` — verified: `packages/ai-parrot/src/parrot/bots/database/toolkits/postgres.py:343`. No table gate exists: `execute_query` at `sql.py:297` calls only `_check_query_safety` · est. ~150 LOC — M6: SQL toolkit gate

Gate every Postgres CRUD table via an async private wrapper around the existing synchronous _resolve_table whitelist. Gate execute_sql with _gate_sql. Influx, Elastic and DocumentDB deny query and schema discovery unless the sentinel is present.

**NOT in scope**: other tasks’ implementation files, clients/base.py, new dependencies, changing RequestScope, or broad refactoring.

**Existing tests may go red (expected — do NOT edit them)**: default deny breaks pre-existing tests that build a gated
toolkit without `data_catalog`; TASK-6234 to TASK-6237 migrate them. Edit ONLY the files listed under "Files to Create /
Modify": editing any other file rejects the whole delivery. Run only the listed Validation Commands.

**Parallelism**: Postgres CRUD gate and deferred non-SQL denial: TASK-6224: serialize writes to packages/ai-parrot/tests/datacatalog/test_sql_toolkit_gate.py.


## Files to Create / Modify


| File | Action | Description |

|---|---|---|

| `packages/ai-parrot/src/parrot/bots/database/toolkits/postgres.py` | MODIFY | Scoped module deliverable |

| `packages/ai-parrot/src/parrot/bots/database/toolkits/influx.py` | MODIFY | Scoped module deliverable |

| `packages/ai-parrot/src/parrot/bots/database/toolkits/elastic.py` | MODIFY | Scoped module deliverable |

| `packages/ai-parrot/src/parrot/bots/database/toolkits/documentdb.py` | MODIFY | Scoped module deliverable |

| `packages/ai-parrot/tests/datacatalog/test_sql_toolkit_gate.py` | MODIFY | Acceptance tests |


## Codebase Contract (Anti-Hallucination)


Verified against checkout `c9e8ca8bc2`. Existing symbols below were reread; feature outputs are explicitly labeled, not claimed to exist.


### Verified Imports


```python
from parrot.datacatalog.models import CatalogAccessDenied
```
declared feature output `packages/ai-parrot/src/parrot/datacatalog/models.py`; available after its producer dependency

```python
from parrot.datacatalog.models import TRUSTED_INTERNAL
```
declared feature output `packages/ai-parrot/src/parrot/datacatalog/models.py`; available after its producer dependency


### Existing Signatures to Use


- `packages/ai-parrot/src/parrot/bots/database/toolkits/postgres.py:343` — `def _resolve_table(self, table: str) -> tuple[str, str, TableMetadata]`; symbol `sym:packages/ai-parrot/src/parrot/bots/database/toolkits/postgres.py#PostgresToolkit._resolve_table`.

- `packages/ai-parrot/src/parrot/bots/database/toolkits/postgres.py:28` — `class PostgresToolkit(SQLToolkit)`; symbol `sym:packages/ai-parrot/src/parrot/bots/database/toolkits/postgres.py#PostgresToolkit`.

- `packages/ai-parrot/src/parrot/bots/database/toolkits/influx.py:15` — `class InfluxDBToolkit(DatabaseToolkit)`; symbol `sym:packages/ai-parrot/src/parrot/bots/database/toolkits/influx.py#InfluxDBToolkit`.

- `packages/ai-parrot/src/parrot/bots/database/toolkits/elastic.py:15` — `class ElasticToolkit(DatabaseToolkit)`; symbol `sym:packages/ai-parrot/src/parrot/bots/database/toolkits/elastic.py#ElasticToolkit`.

- `packages/ai-parrot/src/parrot/bots/database/toolkits/documentdb.py:15` — `class DocumentDBToolkit(DatabaseToolkit)`; symbol `sym:packages/ai-parrot/src/parrot/bots/database/toolkits/documentdb.py#DocumentDBToolkit`.


### Does NOT Exist


- `parrot.catalog` and `ResourceType.CATALOG` are not catalog APIs; do not invent them.

- A named connection registry is not provided. Resolve declared environment variable names only.

- Feature-created files and methods in this task do not exist in the verified baseline; follow the CREATE blocks and producer dependencies.

- `RequestScope.tenants` is not present before FEAT-989; core callers must not import server runtime modules.


## Complexity Contract


```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/bots/database/toolkits/postgres.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/bots/database/toolkits/influx.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/bots/database/toolkits/elastic.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/bots/database/toolkits/documentdb.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/datacatalog/test_sql_toolkit_gate.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/bots/database/toolkits/postgres.py#PostgresToolkit._resolve_table",
    "sym:packages/ai-parrot/src/parrot/bots/database/toolkits/postgres.py#PostgresToolkit",
    "sym:packages/ai-parrot/src/parrot/bots/database/toolkits/influx.py#InfluxDBToolkit",
    "sym:packages/ai-parrot/src/parrot/bots/database/toolkits/elastic.py#ElasticToolkit",
    "sym:packages/ai-parrot/src/parrot/bots/database/toolkits/documentdb.py#DocumentDBToolkit"
  ]
}
```


## Implementation Notes


Use async I/O and existing logging. Preserve existing behavior behind the explicit trusted sentinel; configuration never grants that sentinel. Dependencies are already in the workspace; do not install new libraries. Planning FILL IN markers are permitted here only; completed implementation must contain no placeholders.


## Implementation Blueprint


### Steps (in order)


1. Verify dependency outputs and the anchors below — because code may have moved after decomposition.

2. Apply each declared file block, preserving existing method arguments and return shapes — because callers rely on those contracts.

3. Complete the task-specific scope and acceptance cases — because both successful and denied paths must be observable.

4. Run only the listed validation commands with package PYTHONPATH set for the worktree — because the shared venv points at the main checkout.


### `packages/ai-parrot/src/parrot/bots/database/toolkits/postgres.py` (MODIFY)


- `packages/ai-parrot/src/parrot/bots/database/toolkits/postgres.py:343`; occurrences: 1; exact anchor:
```text
    def _resolve_table(self, table: str) -> tuple[str, str, TableMetadata]:
```
- `packages/ai-parrot/src/parrot/bots/database/toolkits/postgres.py:895`; occurrences: 1; exact anchor:
```text
    async def execute_sql(
```

```python
# Retain synchronous _resolve_table; add a private async wrapper for catalog authorization.
# FILL IN: insert_row/upsert_row/update_row/delete_row/select_rows await the wrapper first.
# Intersect the existing whitelist and view; tenant templates constrain inputs and where clauses.
# At execute_sql before driver execution, preserving params/conn/returning/single_row:
sql = await self._gate_sql(sql)
# FILL IN: tests distinguish read-only SQL gating from explicit CRUD table authorization.
```

**Why**: This preserves the existing call site and behavior while applying the task scope; no other file is authorized.


### `packages/ai-parrot/src/parrot/bots/database/toolkits/influx.py` (MODIFY)


- `packages/ai-parrot/src/parrot/bots/database/toolkits/influx.py:66`; occurrences: 1; exact anchor:
```text
    async def execute_query(
```

```python
from parrot.datacatalog.models import CatalogAccessDenied
# ADD at the entry of execute_query and search_schema, before any driver/cache result:
view = await self._catalog_view()
if view is not None:
    raise CatalogAccessDenied("This toolkit is not yet a catalogued source")
# None from _catalog_view means TRUSTED_INTERNAL; missing data_catalog already raises.
```

**Why**: This preserves the existing call site and behavior while applying the task scope; no other file is authorized.


### `packages/ai-parrot/src/parrot/bots/database/toolkits/elastic.py` (MODIFY)


- `packages/ai-parrot/src/parrot/bots/database/toolkits/elastic.py:45`; occurrences: 1; exact anchor:
```text
    async def execute_query(
```

```python
from parrot.datacatalog.models import CatalogAccessDenied
# ADD at the entry of execute_query and search_schema, before any driver/cache result:
view = await self._catalog_view()
if view is not None:
    raise CatalogAccessDenied("This toolkit is not yet a catalogued source")
# None from _catalog_view means TRUSTED_INTERNAL; missing data_catalog already raises.
```

**Why**: This preserves the existing call site and behavior while applying the task scope; no other file is authorized.


### `packages/ai-parrot/src/parrot/bots/database/toolkits/documentdb.py` (MODIFY)


- `packages/ai-parrot/src/parrot/bots/database/toolkits/documentdb.py:46`; occurrences: 1; exact anchor:
```text
    async def execute_query(
```

```python
from parrot.datacatalog.models import CatalogAccessDenied
# ADD at the entry of execute_query and search_schema, before any driver/cache result:
view = await self._catalog_view()
if view is not None:
    raise CatalogAccessDenied("This toolkit is not yet a catalogued source")
# None from _catalog_view means TRUSTED_INTERNAL; missing data_catalog already raises.
```

**Why**: This preserves the existing call site and behavior while applying the task scope; no other file is authorized.


### `packages/ai-parrot/tests/datacatalog/test_sql_toolkit_gate.py` (MODIFY)


File does not exist in the baseline; it is created by TASK-6224. Do not CREATE it again. After that dependency lands, verify this declared anchor (expected occurrence: 1) before appending:
```text
async def test_execute_query_table_gate() -> None:
```

```python
from parrot.datacatalog.models import TRUSTED_INTERNAL
# FILL IN: add data_catalog=TRUSTED_INTERNAL to each toolkit-internal constructor below.
# Access-control/config tests instead construct a minimal InMemoryCatalogStore/DataCatalog.
# Preserve denial assertions and update helper constructor signatures, not production behavior.
# For catalog-aware default tests, explicitly assert None denies and trusted identity passes.
```

**Why**: This preserves the existing call site and behavior while applying the task scope; no other file is authorized.


### FILL IN checklist


- [ ] `packages/ai-parrot/src/parrot/bots/database/toolkits/postgres.py` — complete the scoped behavior and edge cases described above; bounded by this task’s acceptance criteria.

- [ ] `packages/ai-parrot/src/parrot/bots/database/toolkits/influx.py` — complete the scoped behavior and edge cases described above; bounded by this task’s acceptance criteria.

- [ ] `packages/ai-parrot/src/parrot/bots/database/toolkits/elastic.py` — complete the scoped behavior and edge cases described above; bounded by this task’s acceptance criteria.

- [ ] `packages/ai-parrot/src/parrot/bots/database/toolkits/documentdb.py` — complete the scoped behavior and edge cases described above; bounded by this task’s acceptance criteria.

- [ ] `packages/ai-parrot/tests/datacatalog/test_sql_toolkit_gate.py` — complete the scoped behavior and edge cases described above; bounded by this task’s acceptance criteria.


## Acceptance Criteria


- [ ] AC 23, 26–28: insert/upsert/update/delete/select cannot target a table outside the view; preserve existing identifiers and bound parameters.

- [ ] Global-template CRUD must enforce the effective tenant on row data and predicates; conflicting supplied tenant values are denied.

- [ ] The read-only physical_tables helper cannot authorize DML: CRUD uses the table whitelist/view path, not a fabricated SELECT authorization for arbitrary SQL.

- [ ] Trusted behavior and existing transaction connections remain intact; denied calls never invoke DB clients.


## Validation Commands


- `pytest packages/ai-parrot/tests/datacatalog/test_sql_toolkit_gate.py -q`


## Test Specification


Use the blueprint cases and the acceptance matrix above. Record denied backend calls, not only returned text. Use local fixtures; preserve existing regression assertions. For policy tests, load the actual sample through the installed evaluator. Test logs belong in artifacts/logs/.


## Agent Instructions


1. Provision the feature worktree with `parrot sdd worktree ensure`; implement only the files in this task.

2. Verify all Depends-on tasks are done and any explicit external prerequisite is present.

3. Recheck Codebase Contract and anchor counts before editing; refresh the task contract if dependencies changed a file.

4. Use black (120 columns), ruff and the listed validation commands; preserve unrelated changes.

5. Commit implementation and task state; finalize through `parrot sdd task finalize` with real TaskCompletionEvidence and the implementation HEAD. Do not manually move the task or fabricate completion evidence.


## Completion Note



- Task: TASK-6225
- Feature: data-catalog
- Implementation SHA: b506a74a5e64770b5e69132dc561248fe7657699
- Closed at (UTC): 2026-12-08T03:41:22+00:00
- Fix commits: b506a74a5e64770b5e69132dc561248fe7657699

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| seat_summary | Seat: agy · Backend: google_coding · Model: gemini-4-neon-high · Attempts: 1 · Duration: 494.4s · feedback coder-feedback:d82828d223a5292bcc9db9b9 · MERGE VALIDATION RED: 15 default-deny failures in tests/bots/database/test_sql_toolkit_methods.py, to be migrated by TASK-6236 (task tests 12 passed) |
