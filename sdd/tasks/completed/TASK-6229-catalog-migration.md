# TASK-6229: Catalog migration set and packaging

**Feature**: FEAT-988 — Data Catalog

**Spec**: `sdd/specs/data-catalog.spec.md`

**Status**: done

**Priority**: high

**Estimated effort**: S (1–2h)

**Depends-on**: none

**Assigned-to**: unassigned


## Context


Implement spec module(s) M9 for the default-deny data catalog. The approved spec is authoritative; this task supplies bounded implementation and verification instructions.


## Scope


**Ladder**: R7 · reuses `MetricDefinitionsHandler` — verified: `packages/ai-parrot-server/src/parrot/handlers/metric_definitions.py:29`; `metric_definitions_set` — verified: `packages/ai-parrot-server/src/parrot/server/migrations/providers.py:26`; route registration — verified: `packages/ai-parrot-server/src/parrot/manager/manager.py:2783`. Does NOT Exist `DataCatalogHandler` (query: `grep -rn "datacatalog" packages/ai-parrot-server/src`) · est. ~260 LOC — M9: REST handler and migration

Register data_catalog_set and its entry point; ship the exact catalog DDL and an idempotent structural check. Start the shared handler test module with migration packaging/baseline coverage; the REST task appends its cases later.

**NOT in scope**: other tasks’ implementation files, clients/base.py, new dependencies, changing RequestScope, or broad refactoring.

**Parallelism**: Catalog migration set and packaging: Exclusive shared resource: migration entry-point package metadata and shared DDL registration.


## Files to Create / Modify


| File | Action | Description |

|---|---|---|

| `packages/ai-parrot-server/src/parrot/server/migrations/providers.py` | MODIFY | Scoped module deliverable |

| `packages/ai-parrot-server/src/parrot/server/migrations/sql/data_catalog/001_baseline.sql` | CREATE | Scoped module deliverable |

| `packages/ai-parrot-server/src/parrot/server/migrations/sql/data_catalog/001_baseline.check.sql` | CREATE | Scoped module deliverable |

| `packages/ai-parrot-server/pyproject.toml` | MODIFY | Scoped module deliverable |

| `packages/ai-parrot-server/tests/handlers/test_datacatalog_handler.py` | CREATE | Acceptance tests |


## Codebase Contract (Anti-Hallucination)


Verified against checkout `c9e8ca8bc2`. Existing symbols below were reread; feature outputs are explicitly labeled, not claimed to exist.


### Verified Imports


```python
import pytest
```
standard library / installed project dependency

```python
from unittest.mock import AsyncMock, MagicMock
```
stdlib, or installed dependency verified in pyproject.toml and existing import sites

```python
from parrot.server.migrations.providers import data_catalog_set
```
declared feature extension in `packages/ai-parrot-server/src/parrot/server/migrations/providers.py`; implement in its producer task before importing


### Existing Signatures to Use


- `packages/ai-parrot/src/parrot/migrations/models.py:12` — `class MigrationSet(BaseModel)`; symbol `sym:packages/ai-parrot/src/parrot/migrations/models.py#MigrationSet`.

- `packages/ai-parrot-server/src/parrot/server/migrations/providers.py:6` — `def ui_surfaces_set() -> MigrationSet`; symbol `sym:packages/ai-parrot-server/src/parrot/server/migrations/providers.py#ui_surfaces_set`.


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
      "path": "packages/ai-parrot-server/src/parrot/server/migrations/providers.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/src/parrot/server/migrations/sql/data_catalog/001_baseline.sql",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot-server/src/parrot/server/migrations/sql/data_catalog/001_baseline.check.sql",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot-server/pyproject.toml",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/tests/handlers/test_datacatalog_handler.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/migrations/models.py#MigrationSet",
    "sym:packages/ai-parrot-server/src/parrot/server/migrations/providers.py#ui_surfaces_set"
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


### `packages/ai-parrot-server/src/parrot/server/migrations/providers.py` (MODIFY)


- `packages/ai-parrot-server/src/parrot/server/migrations/providers.py:36`; occurrences: 1; exact anchor:
```text
def recipes_set() -> MigrationSet:
```

```python
# ADD beside metric_definitions_set, before recipes_set; reuse the existing MigrationSet import:
def data_catalog_set() -> MigrationSet:
    """Own navigator.data_catalog only."""
    return MigrationSet(name="data_catalog", package="parrot.server.migrations",
                        resource_dir="sql/data_catalog", tables=("navigator.data_catalog",))
```

**Why**: This preserves the existing call site and behavior while applying the task scope; no other file is authorized.


### `packages/ai-parrot-server/src/parrot/server/migrations/sql/data_catalog/001_baseline.sql` (CREATE)


Whole-file starting point; complete each FILL IN before implementation completion.

```sql
CREATE TABLE IF NOT EXISTS navigator.data_catalog (
    entry_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name VARCHAR(63) NOT NULL,
    tenant VARCHAR(63) NULL,
    category VARCHAR(63) NOT NULL,
    data_type VARCHAR(63) NULL,
    product VARCHAR(63) NULL,
    confidentiality SMALLINT NOT NULL DEFAULT 1,
    kind VARCHAR(32) NOT NULL,
    description TEXT NULL,
    payload JSONB NOT NULL,
    connection_env VARCHAR(127) NULL,
    tenant_key VARCHAR(63) NULL,
    source_tenant VARCHAR(63) NULL,
    metadata JSONB NULL,
    refreshed_at TIMESTAMPTZ NULL,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    version INTEGER NOT NULL DEFAULT 1,
    owner VARCHAR NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (tenant, name),
    CHECK (confidentiality BETWEEN 0 AND 3)
);
CREATE UNIQUE INDEX IF NOT EXISTS data_catalog_global_uq ON navigator.data_catalog (name) WHERE tenant IS NULL;
CREATE INDEX IF NOT EXISTS data_catalog_filter_idx ON navigator.data_catalog (tenant, category, data_type, product);
```

**Why**: This creates the declared module/test boundary without adding another public abstraction.


### `packages/ai-parrot-server/src/parrot/server/migrations/sql/data_catalog/001_baseline.check.sql` (CREATE)


Whole-file starting point; complete each FILL IN before implementation completion.

```sql
-- Check the baseline without changing schema or data.
SELECT to_regclass('navigator.data_catalog') IS NOT NULL
   AND to_regclass('navigator.data_catalog_global_uq') IS NOT NULL
   AND to_regclass('navigator.data_catalog_filter_idx') IS NOT NULL;
```

**Why**: This creates the declared module/test boundary without adding another public abstraction.


### `packages/ai-parrot-server/pyproject.toml` (MODIFY)


- `packages/ai-parrot-server/pyproject.toml:121`; occurrences: 1; exact anchor:
```text
metric_definitions = "parrot.server.migrations.providers:metric_definitions_set"
```

```toml
# ADD beside metric_definitions in the existing migration entry-point table:
data_catalog = "parrot.server.migrations.providers:data_catalog_set"
```

**Why**: This preserves the existing call site and behavior while applying the task scope; no other file is authorized.


### `packages/ai-parrot-server/tests/handlers/test_datacatalog_handler.py` (CREATE)


Whole-file starting point; complete each FILL IN before implementation completion.

```python
"""Focused FEAT-988 acceptance tests; use local fixtures and recording I/O fakes."""
import pytest
from unittest.mock import AsyncMock, MagicMock
from parrot.server.migrations.providers import data_catalog_set

@pytest.mark.asyncio
async def test_migration_set_baseline() -> None:
    """Exercise the same-named spec case and its denial/error boundaries."""
    # FILL IN: arrange local fixtures, call real boundary, assert values and denied I/O.
    raise NotImplementedError
```

**Why**: This creates the declared module/test boundary without adding another public abstraction.


### FILL IN checklist


- [ ] `packages/ai-parrot-server/src/parrot/server/migrations/providers.py` — complete the scoped behavior and edge cases described above; bounded by this task’s acceptance criteria.

- [ ] `packages/ai-parrot-server/src/parrot/server/migrations/sql/data_catalog/001_baseline.sql` — complete the scoped behavior and edge cases described above; bounded by this task’s acceptance criteria.

- [ ] `packages/ai-parrot-server/src/parrot/server/migrations/sql/data_catalog/001_baseline.check.sql` — complete the scoped behavior and edge cases described above; bounded by this task’s acceptance criteria.

- [ ] `packages/ai-parrot-server/pyproject.toml` — complete the scoped behavior and edge cases described above; bounded by this task’s acceptance criteria.

- [ ] `packages/ai-parrot-server/tests/handlers/test_datacatalog_handler.py` — complete the scoped behavior and edge cases described above; bounded by this task’s acceptance criteria.


## Acceptance Criteria


- [ ] AC 8, 42: migration owns navigator.data_catalog only; global unique partial index and filter index are present.

- [ ] Resources are discoverable from installed package metadata; use existing migration packaging/baseline suites as patterns.

- [ ] Do not apply DDL to a shared database during tests; use existing isolated runner/fake conventions.


## Validation Commands


- `pytest packages/ai-parrot-server/tests/handlers/test_datacatalog_handler.py -q`


## Test Specification


Use the blueprint cases and the acceptance matrix above. Record denied backend calls, not only returned text. Use local fixtures; preserve existing regression assertions. For policy tests, load the actual sample through the installed evaluator. Test logs belong in artifacts/logs/.


## Agent Instructions


1. Provision the feature worktree with `parrot sdd worktree ensure`; implement only the files in this task.

2. Verify all Depends-on tasks are done and any explicit external prerequisite is present.

3. Recheck Codebase Contract and anchor counts before editing; refresh the task contract if dependencies changed a file.

4. Use black (120 columns), ruff and the listed validation commands; preserve unrelated changes.

5. Commit implementation and task state; finalize through `parrot sdd task finalize` with real TaskCompletionEvidence and the implementation HEAD. Do not manually move the task or fabricate completion evidence.


## Completion Note



- Task: TASK-6229
- Feature: data-catalog
- Implementation SHA: 4b5aa29d666856fdc511afb68c9d33f89ccb6bea
- Closed at (UTC): 2026-12-08T02:18:07+00:00
- Fix commits: 4b5aa29d666856fdc511afb68c9d33f89ccb6bea

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| seat_summary | Seat: kimi-k3 · Backend: nova · Model: us.moonshotai.kimi-k3 · Attempts: 1 · Duration: 203.7s · Tokens: 912372/7484 · feedback coder-feedback:d1fd4199f4efd0ebda67149f (removed vacuous mock assertions in 4b5aa29d66; test module 2 passed) · packaging suite staleness: issue:f68859f15d43 |
